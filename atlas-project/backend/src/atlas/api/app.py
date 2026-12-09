"""FastAPI application for asynchronous Atlas ingestion."""

import asyncio
import csv
import os
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Query, Response, status
from fastapi.middleware.cors import CORSMiddleware
from openai import AsyncOpenAI

from atlas.api.auth import AuthConfig
from atlas.api.auth import router as auth_router
from atlas.api.fetch import EndpointResult, UpstreamPayloadError, fetch_endpoint
from atlas.api.routes.chat import router as chat_router
from atlas.api.routes.summarize import router as summarize_router
from atlas.api.schemas import (
    CorpusDocumentResponse,
    CreateDocumentRequest,
    DocumentListResponse,
    HealthResponse,
    IngestRequest,
    IngestResponse,
    RejectedRecordResponse,
)
from atlas.ingest import (
    CsvSource,
    IngestError,
    IngestResult,
    IngestSettings,
    run_ingestion,
)
from atlas.ingest.schemas import CorpusRecord
from atlas.ingest.sources import SourceLoadError, SourceRejection
from atlas.llm.contracts import LLMClient
from atlas.llm.provider import OpenAICompatible
from atlas.llm.settings import LLMSettings
from atlas.llm.telemetry import DEFAULT_TELEMETRY_PATH, TelemetryWriter
from atlas.paths import DATA_DIR


@dataclass(slots=True)
class _BufferedSource:
    rows: list[Mapping[str, object] | SourceRejection]
    failed_page: str | None
    retry_count: int
    name: str = "api"

    def load(self) -> Iterator[Mapping[str, object] | SourceRejection]:
        yield from self.rows


def create_app(
    settings: IngestSettings | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    llm_client: LLMClient | None = None,
    llm_settings: LLMSettings | None = None,
    telemetry_path: Path | None = None,
    sample_tickets_path: Path | None = None,
    tickets_csv_path: Path | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configured = settings or IngestSettings.from_env()
        configured_llm = llm_settings or LLMSettings.from_env()
        headers = {"Accept": "application/json"}
        if configured.api_token:
            headers["Authorization"] = f"Bearer {configured.api_token}"
        client = (
            httpx.AsyncClient(
                base_url=configured.api_base_url,
                headers=headers,
                timeout=configured.api_timeout_seconds,
                limits=httpx.Limits(
                    max_connections=configured.max_concurrency,
                    max_keepalive_connections=configured.max_concurrency,
                ),
                transport=transport,
            )
            if configured.api_base_url is not None
            else None
        )
        model_client: OpenAICompatible | None = None
        if llm_client is None and configured_llm.api_key:
            openai_client = AsyncOpenAI(
                api_key=configured_llm.api_key,
                base_url=configured_llm.base_url,
                timeout=configured_llm.timeout_seconds,
                max_retries=2,
            )
            model_client = OpenAICompatible(openai_client, configured_llm.model)
        app.state.settings = configured
        app.state.llm_settings = configured_llm
        app.state.llm = llm_client or model_client
        app.state.telemetry_writer = TelemetryWriter(
            telemetry_path or DEFAULT_TELEMETRY_PATH
        )
        app.state.http_client = client
        app.state.upstream_semaphore = asyncio.Semaphore(
            configured.max_concurrency
        )
        sample_documents = (
            run_ingestion(
                [CsvSource(sample_tickets_path)],
                max_reject_rate=1.0,
            ).records
            if sample_tickets_path is not None
            else []
        )
        app.state.documents = {record.id: record for record in sample_documents}
        app.state.tickets_csv_path = tickets_csv_path or sample_tickets_path
        app.state.documents_lock = asyncio.Lock()
        app.state.auth_config = AuthConfig.from_env()
        app.state.auth_sessions = {}
        app.state.auth_lock = asyncio.Lock()
        try:
            yield
        finally:
            if client is not None:
                await client.aclose()
            if model_client is not None:
                await model_client.aclose()

    app = FastAPI(
        title="Atlas Copilot API",
        description="Asynchronously ingest upstream support records into the Atlas corpus.",
        version="0.2.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Authorization"],
        max_age=600,
    )
    app.include_router(summarize_router)
    app.include_router(auth_router)
    app.include_router(chat_router)

    @app.get("/health", response_model=HealthResponse, tags=["service"])
    async def health() -> HealthResponse:
        return HealthResponse(status="ok")

    @app.post(
        "/ingest",
        response_model=IngestResponse,
        status_code=status.HTTP_200_OK,
        responses={
            409: {"model": IngestResponse, "description": "Quality gate rejected the batch"},
            502: {"description": "The upstream service returned an invalid response"},
            503: {"description": "No upstream API is configured"},
        },
        tags=["ingestion"],
    )
    async def ingest(
        request: IngestRequest,
        response: Response,
    ) -> IngestResponse:
        configured: IngestSettings = app.state.settings
        client: httpx.AsyncClient | None = app.state.http_client
        if client is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="ATLAS_API_BASE_URL is not configured",
            )

        try:
            fetched = await asyncio.gather(
                *(
                    fetch_endpoint(
                        client,
                        endpoint,
                        semaphore=app.state.upstream_semaphore,
                        settings=configured,
                    )
                    for endpoint in request.endpoints
                )
            )
        except httpx.HTTPStatusError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Upstream returned HTTP {exc.response.status_code}",
            ) from exc
        except (httpx.RequestError, SourceLoadError, UpstreamPayloadError) as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Upstream ingestion failed: {exc}",
            ) from exc

        quality_gate_passed = True
        try:
            result = await asyncio.to_thread(
                _run_ingestion,
                fetched,
                request.max_reject_rate
                if request.max_reject_rate is not None
                else configured.max_reject_rate,
            )
        except IngestError as exc:
            result = exc.result
            quality_gate_passed = False
            response.status_code = status.HTTP_409_CONFLICT

        records_stored = 0
        if quality_gate_passed:
            async with app.state.documents_lock:
                for record in result.records:
                    app.state.documents[record.id] = record
                records_stored = len(result.records)

        return _response_from_result(
            result,
            quality_gate_passed=quality_gate_passed,
            records_stored=records_stored,
        )

    @app.post(
        "/documents",
        response_model=CorpusDocumentResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["documents"],
    )
    async def create_document(request: CreateDocumentRequest) -> CorpusDocumentResponse:
        """Create a ticket from the UI, append it to tickets.csv, and cache it."""
        csv_path: Path | None = app.state.tickets_csv_path
        if csv_path is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Ticket CSV storage is not configured",
            )

        async with app.state.documents_lock:
            try:
                csv_path.parent.mkdir(parents=True, exist_ok=True)
                expected = [
                    "id", "title", "priority", "category", "created_at",
                    "closed_at", "customer_id", "tags", "description",
                ]
                if csv_path.is_file():
                    with csv_path.open(newline="", encoding="utf-8-sig") as file:
                        reader = csv.DictReader(file)
                        fieldnames = reader.fieldnames
                        existing_rows = list(reader)
                else:
                    fieldnames = None
                    existing_rows = []

                if fieldnames is None:
                    fieldnames = expected.copy()
                    with csv_path.open("w", newline="", encoding="utf-8-sig") as file:
                        csv.DictWriter(file, fieldnames=fieldnames).writeheader()
                else:
                    required = set(expected).difference({"description"})
                    missing = required.difference(fieldnames)
                    if missing:
                        raise HTTPException(
                            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                            detail=(
                                "tickets.csv is missing columns: "
                                f"{', '.join(sorted(missing))}"
                            ),
                        )
                    if "description" not in fieldnames:
                        fieldnames = [*fieldnames, "description"]
                        with csv_path.open("w", newline="", encoding="utf-8-sig") as file:
                            migration_writer = csv.DictWriter(
                                file, fieldnames=fieldnames
                            )
                            migration_writer.writeheader()
                            migration_writer.writerows(existing_rows)

                existing_ids = []
                for existing_row in existing_rows:
                    try:
                        existing_ids.append(int(existing_row["id"]))
                    except (KeyError, TypeError, ValueError):
                        continue
                next_id = max(existing_ids, default=0) + 1
                created_at = datetime.now(timezone.utc)
                row = {
                    "id": next_id,
                    "title": request.title,
                    "priority": request.priority,
                    "category": request.category,
                    "created_at": created_at.isoformat(),
                    "closed_at": "",
                    "customer_id": request.customer_id,
                    "tags": "; ".join(request.tags),
                    "description": request.text,
                }
                with csv_path.open("a", newline="", encoding="utf-8-sig") as file:
                    writer = csv.DictWriter(file, fieldnames=fieldnames)
                    writer.writerow(row)
            except HTTPException:
                raise
            except OSError as exc:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Could not save ticket: {exc}",
                ) from exc

            document = CorpusRecord(
                id=f"ticket:{next_id}",
                source="csv",
                kind="ticket",
                title=request.title,
                text=request.text,
                created_at=created_at,
                metadata={
                    "priority": request.priority,
                    "status": "open",
                    "category": request.category,
                    "customer_id": request.customer_id,
                    "tags": ",".join(request.tags),
                },
            )
            app.state.documents[document.id] = document

        return CorpusDocumentResponse(
            id=document.id,
            source=document.source,
            kind=document.kind,
            title=document.title,
            text=document.text,
            created_at=document.created_at.isoformat() if document.created_at else None,
            metadata=document.metadata,
        )

    @app.get(
        "/documents/{doc_id}",
        response_model=CorpusDocumentResponse,
        tags=["documents"],
    )
    async def get_document(doc_id: str) -> CorpusDocumentResponse:
        async with app.state.documents_lock:
            document = app.state.documents.get(doc_id)
        if document is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Document '{doc_id}' was not found",
            )
        return CorpusDocumentResponse(
            id=document.id,
            source=document.source,
            kind=document.kind,
            title=document.title,
            text=document.text,
            created_at=document.created_at.isoformat() if document.created_at else None,
            metadata=document.metadata,
        )

    @app.get(
        "/documents",
        response_model=DocumentListResponse,
        tags=["documents"],
    )
    async def list_documents(
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> DocumentListResponse:
        async with app.state.documents_lock:
            documents = sorted(
                app.state.documents.values(),
                key=lambda item: item.id,
            )
            total = len(documents)
            items = documents[offset : offset + limit]
        return DocumentListResponse(
            items=[
                CorpusDocumentResponse(
                    id=item.id,
                    source=item.source,
                    kind=item.kind,
                    title=item.title,
                    text=item.text,
                    created_at=item.created_at.isoformat()
                    if item.created_at is not None
                    else None,
                    metadata=item.metadata,
                )
                for item in items
            ],
            total=total,
            limit=limit,
            offset=offset,
        )

    return app


def _combine_results(results: list[EndpointResult]) -> _BufferedSource:
    failures = [
        f"endpoint {endpoint_index + 1}, page {result.failed_page}"
        for endpoint_index, result in enumerate(results)
        if result.failed_page is not None
    ]
    return _BufferedSource(
        rows=[row for result in results for row in result.rows],
        failed_page="; ".join(failures) if failures else None,
        retry_count=sum(result.retries for result in results),
    )


def _run_ingestion(
    results: list[EndpointResult],
    max_reject_rate: float,
) -> IngestResult:
    return run_ingestion(
        [_combine_results(results)],
        max_reject_rate=max_reject_rate,
    )


def _response_from_result(
    result: IngestResult,
    *,
    quality_gate_passed: bool,
    records_stored: int,
) -> IngestResponse:
    rejected = [
        RejectedRecordResponse(
            source=item.source,
            record_id=item.record_id,
            reason=item.reason,
        )
        for item in result.rejects
    ]
    return IngestResponse(
        records_stored=records_stored,
        rejected=rejected,
        duplicate_ids=result.duplicate_ids,
        reject_rate=result.reject_rate,
        complete=result.complete,
        retries=result.retries,
        failed_pages=result.failed_pages,
        quality_gate_passed=quality_gate_passed,
    )


def _cors_origins() -> list[str]:
    configured = os.getenv(
        "ATLAS_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    )
    return [origin.strip() for origin in configured.split(",") if origin.strip()]


_SAMPLE_TICKETS_PATH = DATA_DIR / "tickets.csv"
app = create_app(
    sample_tickets_path=(
        _SAMPLE_TICKETS_PATH if _SAMPLE_TICKETS_PATH.is_file() else None
    ),
    tickets_csv_path=_SAMPLE_TICKETS_PATH,
)
