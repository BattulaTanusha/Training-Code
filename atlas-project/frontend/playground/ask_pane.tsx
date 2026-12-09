import {
  Component,
  Suspense,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { authorizedFetch } from "./src/auth/token";
import {
  QueryErrorResetBoundary,
  useMutation,
  useQuery,
  useQueryClient,
  useSuspenseQuery,
} from "@tanstack/react-query";

type AskState = "idle" | "sending" | "error" | "done";
type Message = {
  role: "assistant" | "user";
  text: string;
};
type DocumentRecord = {
  id: string;
  source: "markdown" | "csv" | "api";
  kind: "document" | "ticket";
  title: string;
  text: string;
  created_at: string | null;
  metadata: Record<string, string>;
};
type DocumentListResponse = {
  items: DocumentRecord[];
  total: number;
  limit: number;
  offset: number;
};
type CreateDocumentInput = {
  title: string;
  text: string;
  priority: "low" | "medium" | "high";
  category: string;
  customer_id: string;
  tags: string[];
};

type StreamEvent = {
  event: string;
  data: { text?: string; stage?: string; kind?: string; message?: string };
};

const initialMessages: Message[] = [
  {
    role: "assistant",
    text: "Hi! I’m Atlas. Ask a question and I’ll show you how the Ask Pane handles it.",
  },
];

function validateQuestion(question: string): string {
  const length = question.trim().length;

  if (length === 0) {
    return "Enter a question before asking.";
  }
  if (length < 3) {
    return "Your question must be at least 3 characters.";
  }
  if (length > 500) {
    return "Your question must be 500 characters or fewer.";
  }
  return "";
}

async function fakeSend(question: string): Promise<string> {
  await new Promise<void>((resolve) => window.setTimeout(resolve, 800));

  if (Math.random() < 1 / 3) {
    throw new Error("The simulated request failed.");
  }

  return `I received: “${question}” This is a simulated reply from the Ask Pane.`;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function getApiError(response: Response): Promise<ApiError> {
  let message = `Request failed with status ${response.status}.`;

  try {
    const body: unknown = await response.json();
    if (typeof body === "object" && body !== null && "detail" in body) {
      const detail = body.detail;
      if (typeof detail === "string") {
        message = detail;
      } else if (Array.isArray(detail)) {
        message = detail
          .map((item) =>
            typeof item === "object" &&
            item !== null &&
            "msg" in item &&
            typeof item.msg === "string"
              ? item.msg
              : "The request was invalid.",
          )
          .join(" ");
      }
    } else if (
      typeof body === "object" &&
      body !== null &&
      "quality_gate_passed" in body &&
      body.quality_gate_passed === false &&
      "rejected" in body &&
      Array.isArray(body.rejected)
    ) {
      message = `The quality gate rejected the batch (${body.rejected.length} records rejected).`;
    }
  } catch {
    message = `Request failed with status ${response.status}.`;
  }

  return new ApiError(response.status, message);
}

async function loadDocuments(signal: AbortSignal): Promise<DocumentListResponse> {
  const response = await authorizedFetch("/api/documents?limit=100", { signal });
  if (!response.ok) {
    throw await getApiError(response);
  }

  return (await response.json()) as DocumentListResponse;
}

async function createDocument(input: CreateDocumentInput): Promise<DocumentRecord> {
  const response = await authorizedFetch("/api/documents", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  if (!response.ok) throw await getApiError(response);
  return (await response.json()) as DocumentRecord;
}

async function loadDocument(id: string, signal: AbortSignal): Promise<DocumentRecord> {
  const timeoutSignal = AbortSignal.timeout(3000);
  const combinedSignal = AbortSignal.any([signal, timeoutSignal]);
  try {
    const response = await authorizedFetch(`/api/documents/${encodeURIComponent(id)}`, {
      signal: combinedSignal,
    });
    if (!response.ok) throw await getApiError(response);
    return (await response.json()) as DocumentRecord;
  } catch (error) {
    if (timeoutSignal.aborted && !signal.aborted) {
      throw new ApiError(408, "The document request timed out after 3 seconds.");
    }
    throw error;
  }
}

async function* readSSE(response: Response): AsyncGenerator<StreamEvent> {
  if (!response.body) throw new Error("The server returned an empty stream.");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        const event = /^event:\s*(.+)$/m.exec(frame)?.[1] ?? "message";
        const data = frame.split(/\r?\n/)
          .filter((line) => line.startsWith("data:"))
          .map((line) => line.slice(5).trim())
          .join("\n");
        if (data) yield { event, data: JSON.parse(data) as StreamEvent["data"] };
      }
    }
    if (buffer.trim()) {
      const event = /^event:\s*(.+)$/m.exec(buffer)?.[1] ?? "message";
      const data = buffer.split(/\r?\n/)
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).trim())
        .join("\n");
      if (data) yield { event, data: JSON.parse(data) as StreamEvent["data"] };
    }
  } finally {
    reader.releaseLock();
  }
}

class DocumentErrorBoundary extends Component<{
  children: ReactNode;
  onReset: () => void;
}, { hasError: boolean }> {
  state = { hasError: false };

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="document-error" role="alert">
          <p>Could not load this document.</p>
          <button className="document-add-button" onClick={() => {
            this.setState({ hasError: false });
            this.props.onReset();
          }}>Retry</button>
        </div>
      );
    }
    return this.props.children;
  }
}

function DocumentDetails({ id }: { id: string }) {
  const { data } = useSuspenseQuery({
    queryKey: ["document", id],
    queryFn: ({ signal }) => loadDocument(id, signal),
    retry: false,
  });
  return (
    <article className="loaded-document">
      <span>{data.id}</span>
      <h3>{data.title}</h3>
      <p>{data.text}</p>
    </article>
  );
}

export default function AskPanePlayground() {
  const [question, setQuestion] = useState("");
  const [status, setStatus] = useState<AskState>("idle");
  const [touched, setTouched] = useState(false);
  const [messages, setMessages] = useState<Message[]>(initialMessages);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [documentId, setDocumentId] = useState("");
  const [newTitle, setNewTitle] = useState("");
  const [newText, setNewText] = useState("");
  const [newPriority, setNewPriority] = useState<"low" | "medium" | "high">("medium");
  const [streamText, setStreamText] = useState("");
  const [streamStatus, setStreamStatus] = useState<"idle" | "streaming" | "done" | "stopped" | "error">("idle");
  const [streamError, setStreamError] = useState("");
  const streamController = useRef<AbortController | null>(null);
  const queryClient = useQueryClient();
  const documentsQuery = useQuery({
    queryKey: ["documents"],
    queryFn: ({ signal }) => loadDocuments(signal),
    select: (result) => result.items,
  });
  const createMutation = useMutation({
    mutationFn: createDocument,
    onSuccess: async (created) => {
      queryClient.setQueryData(["document", created.id], created);
      setDocumentId(created.id);
      setNewTitle("");
      setNewText("");
      await queryClient.invalidateQueries({ queryKey: ["documents"] });
    },
  });

  useEffect(() => () => {
    streamController.current?.abort();
    streamController.current = null;
  }, []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && streamController.current) {
        streamController.current.abort();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const validationError = validateQuestion(question);
  const visibleValidationError = touched ? validationError : "";
  const documents = documentsQuery.data ?? [];
  const selectedDocument =
    documents.find(({ id }) => id === documentId) ?? documents[0];

  useEffect(() => {
    if (status !== "sending") {
      setElapsedSeconds(0);
      return;
    }

    const startedAt = Date.now();
    const intervalId = window.setInterval(() => {
      setElapsedSeconds((Date.now() - startedAt) / 1000);
    }, 100);

    return () => window.clearInterval(intervalId);
  }, [status]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setTouched(true);

    if (status === "sending" || validationError) {
      return;
    }

    const submittedQuestion = question.trim();
    setStatus("sending");

    try {
      const reply = await fakeSend(submittedQuestion);
      setMessages((currentMessages) => [
        ...currentMessages,
        { role: "user", text: submittedQuestion },
        { role: "assistant", text: reply },
      ]);
      setQuestion("");
      setTouched(false);
      setStatus("done");
    } catch {
      setStatus("error");
    }
  }

  function handleQuestionChange(value: string) {
    setQuestion(value);
    if (status !== "sending") {
      setStatus("idle");
    }
  }

  function handleCreateDocument(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    createMutation.mutate({
      title: newTitle.trim(),
      text: newText.trim(),
      priority: newPriority,
      category: "general",
      customer_id: "",
      tags: ["playground"],
    });
  }

  async function startStream(fail = false) {
    streamController.current?.abort();
    const controller = new AbortController();
    streamController.current = controller;
    setStreamText("");
    setStreamError("");
    setStreamStatus("streaming");
    try {
      const response = await authorizedFetch(`/api/chat/stream${fail ? "?fail=true" : ""}`, {
        method: "POST",
        signal: controller.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: question.trim() || "Give me an IT support summary." }),
      });
      if (!response.ok) throw await getApiError(response);
      for await (const frame of readSSE(response)) {
        if (streamController.current !== controller || controller.signal.aborted) return;
        if (frame.event === "token") setStreamText((current) => current + (frame.data.text ?? ""));
        if (frame.event === "error") {
          setStreamError(frame.data.message ?? "The stream failed.");
          setStreamStatus("error");
          return;
        }
        if (frame.event === "done") setStreamStatus("done");
      }
      if (streamController.current === controller && !controller.signal.aborted) {
        setStreamStatus((current) => current === "streaming" ? "done" : current);
      }
    } catch (error) {
      if (streamController.current !== controller) return;
      if (controller.signal.aborted) {
        setStreamStatus("stopped");
      } else {
        setStreamError(error instanceof Error ? error.message : "Stream request failed.");
        setStreamStatus("error");
      }
    }
  }

  function stopStream() {
    streamController.current?.abort();
  }

  const statusLabel: Record<AskState, string> = {
    idle: "Ready when you are",
    sending: `Sending · ${elapsedSeconds.toFixed(1)}s`,
    error: "Couldn’t send that question. Your draft is still here.",
    done: "Answer ready",
  };

  return (
    <div className="ask-playground">
      <style>{styles}</style>
      <header className="page-heading">
        <div>
          <p className="eyebrow">REACT STATE + FORMS</p>
          <h1>Build an Ask Pane</h1>
          <p className="page-description">
            Model the request lifecycle, connect a controlled form, and manage
            effect cleanup.
          </p>
        </div>
        <span className="lesson-badge">Try it 1–5</span>
      </header>

      <section className="ask-card" aria-label="Ask Pane demo">
        <div className="pane-header">
          <div className="brand-mark" aria-hidden="true">
            A
          </div>
          <div className="pane-title">
            <h2>Ask Atlas</h2>
            <p>Ticket assistant · local demo</p>
          </div>
          <span className={`status-pill status-${status}`} role="status">
            <span className="status-dot" aria-hidden="true" />
            {statusLabel[status]}
          </span>
        </div>

        <div className="conversation">
          {messages.map((message, index) => (
            <article
              className={`message message-${message.role}`}
              key={`${message.role}-${index}`}
            >
              {message.role === "assistant" && (
                <span className="message-avatar" aria-hidden="true">
                  A
                </span>
              )}
              <p>{message.text}</p>
            </article>
          ))}
          {status === "sending" && (
            <p className="sending-note">
              <span className="loading-dot" aria-hidden="true" />
              Atlas is thinking... {elapsedSeconds.toFixed(1)}s elapsed
            </p>
          )}
        </div>

        <form className="ask-form" onSubmit={handleSubmit} noValidate>
          <label htmlFor="ask-question">Your question</label>
          <div className="input-shell">
            <textarea
              id="ask-question"
              name="question"
              rows={3}
              maxLength={500}
              placeholder="Ask about a ticket, a customer, or a trend..."
              value={question}
              onChange={(event) => handleQuestionChange(event.target.value)}
              onBlur={() => setTouched(true)}
              aria-invalid={Boolean(visibleValidationError)}
              aria-describedby="question-hint question-count question-error"
            />
            <div className="input-footer">
              <span id="question-hint">3–500 characters</span>
              <span id="question-count">{question.length}/500</span>
            </div>
          </div>
          <div className="form-feedback">
            <p className="validation-error" id="question-error" role="alert">
              {visibleValidationError}
            </p>
            {status === "error" && (
              <p className="send-error" role="alert">
                The demo request failed. Edit your draft or try sending again.
              </p>
            )}
          </div>
          <button className="submit-button" type="submit" disabled={status === "sending"}>
            {status === "sending" ? "Sending..." : "Ask Atlas"}
            {status !== "sending" && <span aria-hidden="true">→</span>}
          </button>
        </form>

        <footer className="pane-footer">
          <span>Try it 1</span>
          <p>
            <code>AskState</code> models idle, sending, error, and done.
          </p>
          <span className="footer-divider" aria-hidden="true" />
          <span>Try it 2</span>
          <p>Controlled input, derived validation, and draft-safe retries.</p>
          <span className="footer-divider" aria-hidden="true" />
          <span>Try it 3</span>
          <p>Cache document lists, then invalidate after a successful add.</p>
        </footer>
      </section>
      <section className="document-card" aria-labelledby="document-heading">
        <div className="document-heading">
          <div>
            <p className="eyebrow">TRY IT 3 · CACHE + INVALIDATION</p>
            <h2 id="document-heading">Cached documents</h2>
            <p>
              The list stays fresh for 30 seconds. Adding a document invalidates
              and refreshes the list.
            </p>
          </div>
          <label className="document-select-label" htmlFor="document-id">
            Document ID
            <select
              id="document-id"
              value={selectedDocument?.id ?? ""}
              onChange={(event) => setDocumentId(event.target.value)}
              disabled={documents.length === 0}
            >
              {documents.map((document) => (
                <option key={document.id} value={document.id}>
                  {document.id}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div
          className="document-result"
          aria-live="polite"
          aria-busy={documentsQuery.isFetching}
        >
          {documentsQuery.isPending && (
            <p className="document-message">
              <span className="loading-dot" aria-hidden="true" />
              Loading documents...
            </p>
          )}
          {selectedDocument && (
            <article className="loaded-document">
              <span>{selectedDocument.id}</span>
              <h3>{selectedDocument.title}</h3>
              <p>{selectedDocument.text}</p>
            </article>
          )}
          {documentsQuery.isError && (
            <p className="document-error" role="alert">
              {documentsQuery.error.message}
            </p>
          )}
          {documentsQuery.isFetching && !documentsQuery.isPending && (
            <p className="cache-message">Refreshing stale document cache...</p>
          )}
        </div>
        <div className="document-actions">
          <p>Create a ticket in the API. The server appends it to data/tickets.csv.</p>
          <form className="document-create-form" onSubmit={handleCreateDocument}>
            <input aria-label="Document title" placeholder="Ticket title" value={newTitle}
              onChange={(event) => setNewTitle(event.target.value)} minLength={3} required />
            <input aria-label="Document description" placeholder="Description" value={newText}
              onChange={(event) => setNewText(event.target.value)} required />
            <select aria-label="Priority" value={newPriority}
              onChange={(event) => setNewPriority(event.target.value as "low" | "medium" | "high")}>
              <option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option>
            </select>
            <button className="document-add-button" type="submit" disabled={createMutation.isPending}>
              {createMutation.isPending ? "Creating..." : "Create document"}
            </button>
          </form>
        </div>
        {createMutation.isError && (
          <p className="document-error mutation-error" role="alert">{createMutation.error.message}</p>
        )}
        {createMutation.isSuccess && (
          <p className="cache-message mutation-error" role="status">
            Created {createMutation.data.id} and saved it to tickets.csv.
          </p>
        )}
      </section>

      <section className="document-card" aria-labelledby="cancel-heading">
        <div className="document-heading">
          <div>
            <p className="eyebrow">TRY IT 4 · CANCEL + RECOVER</p>
            <h2 id="cancel-heading">Cancellable document request</h2>
            <p>Switch document IDs to cancel the previous request. Each request has a 3-second timeout.</p>
          </div>
        </div>
        <div className="document-result">
          {selectedDocument ? (
            <QueryErrorResetBoundary>
              {({ reset }) => (
                <DocumentErrorBoundary key={selectedDocument.id} onReset={reset}>
                  <Suspense fallback={<p className="document-message">Loading document...</p>}>
                    <DocumentDetails id={selectedDocument.id} />
                  </Suspense>
                </DocumentErrorBoundary>
              )}
            </QueryErrorResetBoundary>
          ) : <p className="document-message">Create or load a document to try cancellation.</p>}
        </div>
        <div className="document-actions">
          <p>Open DevTools → Network, select Slow 4G, and switch IDs quickly. Stop the API to test Retry.</p>
          <button className="document-add-button" type="button" onClick={() => documentsQuery.refetch()}>
            Reload document list
          </button>
        </div>
      </section>

      <section className="document-card" aria-labelledby="stream-heading">
        <div className="document-heading">
          <div>
            <p className="eyebrow">TRY IT 5 · SERVER-SENT EVENTS</p>
            <h2 id="stream-heading">Stream from the server</h2>
            <p>Words arrive as SSE frames. Fail mode sends an error event after word 20.</p>
          </div>
          <span className={`status-pill status-${streamStatus === "error" ? "error" : streamStatus === "done" ? "done" : streamStatus === "streaming" ? "sending" : "idle"}`} role="status">
            {streamStatus === "idle" ? "Ready" : streamStatus}
          </span>
        </div>
        <p className="stream-status" role="status">{streamStatus === "streaming" ? "Writing answer…" : streamStatus === "done" ? "Answer ready" : streamStatus === "stopped" ? "Stream stopped" : streamStatus === "error" ? "Answer interrupted" : "Ready to stream"}</p>
        <div className="stream-output" aria-busy={streamStatus === "streaming"}>
          {streamText || (streamStatus === "streaming" ? "Waiting for first token..." : "Your streamed answer will appear here.")}
        </div>
        {streamError && <p className="document-error mutation-error" role="alert">{streamError}</p>}
        <div className="document-actions">
          <p>Stop keeps the text received so far. Fail mode keeps partial text and displays Retry.</p>
          <div className="document-create-form">
            <button className="document-add-button" type="button" onClick={() => startStream(false)} disabled={streamStatus === "streaming"}>Stream answer</button>
            <button className="document-add-button" type="button" onClick={() => startStream(true)} disabled={streamStatus === "streaming"}>Try fail mode</button>
            <button className="document-add-button" type="button" onClick={stopStream} disabled={streamStatus !== "streaming"}>Stop</button>
            {streamStatus === "error" && <button className="document-add-button" type="button" onClick={() => startStream(false)}>Retry</button>}
          </div>
        </div>
      </section>
      <p className="demo-note">
        Document creation and reads use the Atlas API. Try it 4 demonstrates cancellation and recovery; Try it 5 demonstrates SSE streaming.
      </p>
    </div>
  );
}

const styles = `
  :root {
    color-scheme: light;
    font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    color: #202b3c;
    background: #f3f6fa;
    font-synthesis: none;
    text-rendering: optimizeLegibility;
  }

  * { box-sizing: border-box; }

  body { margin: 0; min-width: 320px; min-height: 100vh; }

  .ask-playground {
    min-height: 100vh;
    padding: 64px 24px;
    background:
      radial-gradient(ellipse at 50% 0%, rgba(201, 220, 250, .55), transparent 48%),
      #f3f6fa;
  }

  .page-heading, .ask-card, .document-card { width: min(100%, 820px); margin: 0 auto; }
  .page-heading { display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; margin-bottom: 28px; }
  .eyebrow { margin: 0 0 12px; color: #526b92; font-size: 11px; font-weight: 750; letter-spacing: .14em; }
  .page-heading h1 { margin: 0; color: #18243a; font-size: clamp(30px, 5vw, 40px); letter-spacing: -.045em; line-height: 1.1; }
  .page-description { margin: 10px 0 0; color: #637087; font-size: 15px; line-height: 1.55; }
  .lesson-badge { flex: 0 0 auto; margin-top: 4px; padding: 8px 12px; border: 1px solid #d5dfed; border-radius: 999px; background: rgba(255,255,255,.72); color: #526b92; font-size: 12px; font-weight: 700; }

  .ask-card { overflow: hidden; border: 1px solid #e0e6ef; border-radius: 20px; background: #fff; box-shadow: 0 20px 55px rgba(32, 54, 91, .09); }
  .pane-header { display: flex; align-items: center; gap: 12px; padding: 20px 24px; border-bottom: 1px solid #edf0f5; }
  .brand-mark, .message-avatar { display: grid; flex: 0 0 auto; place-items: center; border-radius: 12px; background: #294c85; color: #fff; font-weight: 750; }
  .brand-mark { width: 40px; height: 40px; font-size: 17px; }
  .pane-title { min-width: 0; }
  .pane-title h2 { margin: 0; color: #202b3c; font-size: 15px; }
  .pane-title p { margin: 4px 0 0; color: #7b8799; font-size: 12px; }
  .status-pill { display: inline-flex; align-items: center; gap: 7px; margin-left: auto; padding: 7px 10px; border-radius: 999px; background: #f3f5f8; color: #647086; font-size: 11px; font-weight: 650; }
  .status-dot, .loading-dot { width: 7px; height: 7px; border-radius: 50%; background: #94a0b2; }
  .status-sending { background: #eef4ff; color: #315b9b; }
  .status-sending .status-dot, .loading-dot { background: #4a78c2; }
  .status-error { background: #fff1ef; color: #a63c30; }
  .status-error .status-dot { background: #d65d4e; }
  .status-done { background: #eaf7ef; color: #287348; }
  .status-done .status-dot { background: #36a269; }

  .conversation { display: flex; min-height: 250px; flex-direction: column; gap: 16px; padding: 26px 24px; background: #fbfcfe; }
  .message { display: flex; max-width: 88%; align-items: flex-start; gap: 10px; }
  .message-user { align-self: flex-end; }
  .message p { margin: 0; padding: 12px 15px; border: 1px solid #e8edf4; border-radius: 4px 15px 15px; background: #fff; color: #39465a; font-size: 14px; line-height: 1.55; overflow-wrap: anywhere; }
  .message-user p { border-color: #315b9b; border-radius: 15px 4px 15px 15px; background: #315b9b; color: #fff; }
  .message-avatar { width: 28px; height: 28px; border-radius: 9px; font-size: 12px; }
  .sending-note { display: flex; align-items: center; gap: 8px; margin: 0 0 0 38px; color: #637087; font-size: 12px; }
  .loading-dot { animation: pulse 1s ease-in-out infinite; }
  @keyframes pulse { 50% { opacity: .35; transform: scale(.8); } }

  .ask-form { padding: 22px 24px 20px; }
  .ask-form label { display: block; margin-bottom: 9px; color: #344156; font-size: 13px; font-weight: 700; }
  .input-shell { padding: 12px 14px 9px; border: 1px solid #dce3ed; border-radius: 12px; background: #fff; transition: border-color .15s, box-shadow .15s; }
  .input-shell:focus-within { border-color: #5b7fba; box-shadow: 0 0 0 3px rgba(73, 116, 183, .12); }
  textarea { display: block; width: 100%; min-height: 70px; resize: vertical; border: 0; outline: 0; background: transparent; color: #202b3c; font: inherit; font-size: 14px; line-height: 1.5; }
  textarea::placeholder { color: #9aa5b5; }
  .input-footer { display: flex; justify-content: space-between; gap: 12px; color: #8b96a7; font-size: 11px; }
  .form-feedback { min-height: 20px; padding-top: 6px; }
  .form-feedback p { margin: 0; font-size: 12px; line-height: 1.4; }
  .validation-error, .send-error { color: #b5473b; }
  .send-error { padding-top: 3px; }
  .submit-button { display: flex; min-width: 126px; align-items: center; justify-content: center; gap: 12px; margin-left: auto; padding: 11px 16px; border: 0; border-radius: 10px; background: #294c85; color: #fff; cursor: pointer; font: inherit; font-size: 13px; font-weight: 700; transition: background .15s, transform .15s; }
  .submit-button:hover:not(:disabled) { transform: translateY(-1px); background: #203d6d; }
  .submit-button:focus-visible { outline: 3px solid rgba(73, 116, 183, .35); outline-offset: 2px; }
  .submit-button:disabled { cursor: wait; opacity: .68; }

  .pane-footer { display: flex; flex-wrap: wrap; align-items: center; gap: 7px 9px; padding: 13px 24px; border-top: 1px solid #edf0f5; background: #fff; color: #7a8698; font-size: 11px; }
  .pane-footer > span:not(.footer-divider) { color: #506b97; font-weight: 750; }
  .pane-footer p { margin: 0; }
  .pane-footer code { color: #445a7d; font-size: 11px; }
  .footer-divider { width: 1px; height: 14px; margin: 0 5px; background: #dce3ed; }
  .demo-note { margin: 15px auto 0; color: #7a8698; text-align: center; font-size: 12px; line-height: 1.5; }

  .document-card { margin-top: 20px; overflow: hidden; border: 1px solid #e0e6ef; border-radius: 16px; background: #fff; box-shadow: 0 12px 35px rgba(32, 54, 91, .06); }
  .document-heading { display: flex; justify-content: space-between; align-items: flex-end; gap: 20px; padding: 20px 24px; }
  .document-heading .eyebrow { margin-bottom: 8px; }
  .document-heading h2 { margin: 0; color: #202b3c; font-size: 19px; letter-spacing: -.025em; }
  .document-heading > div > p:last-child { margin: 6px 0 0; color: #7a8698; font-size: 12px; line-height: 1.5; }
  .document-select-label { display: grid; flex: 0 0 auto; gap: 6px; color: #526077; font-size: 11px; font-weight: 700; }
  .document-select-label select { min-width: 154px; padding: 9px 30px 9px 10px; border: 1px solid #dce3ed; border-radius: 9px; background: #fff; color: #344156; font: inherit; font-size: 12px; }
  .document-select-label select:focus-visible, .document-add-button:focus-visible { outline: 3px solid rgba(73, 116, 183, .28); outline-offset: 2px; }
  .document-result { min-height: 92px; padding: 17px 24px; border-top: 1px solid #edf0f5; border-bottom: 1px solid #edf0f5; background: #fbfcfe; }
  .document-message { display: flex; align-items: center; gap: 9px; margin: 0; color: #637087; font-size: 13px; }
  .cache-message { margin: 8px 0 0; color: #637087; font-size: 11px; }
  .loaded-document > span { color: #526b92; font-size: 10px; font-weight: 750; letter-spacing: .08em; text-transform: uppercase; }
  .loaded-document h3 { margin: 5px 0; color: #28354a; font-size: 15px; }
  .loaded-document p { margin: 0; color: #637087; font-size: 13px; line-height: 1.5; }
  .document-error { margin: 0; color: #b5473b; font-size: 13px; }
  .document-actions { display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 12px 24px; }
  .document-actions p { margin: 0; color: #7a8698; font-size: 11px; line-height: 1.5; }
  .document-create-form { display: flex; flex: 0 0 auto; flex-wrap: wrap; gap: 8px; }
  .document-create-form input, .document-create-form select { min-width: 120px; padding: 8px 10px; border: 1px solid #dce3ed; border-radius: 8px; color: #344156; font: inherit; font-size: 11px; }
  .stream-status { margin: 0; padding: 10px 24px 0; color: #526b92; font-size: 12px; font-weight: 650; }
  .stream-output { min-height: 110px; padding: 18px 24px; border-top: 1px solid #edf0f5; border-bottom: 1px solid #edf0f5; background: #fbfcfe; color: #39465a; font-size: 13px; line-height: 1.7; white-space: pre-wrap; }
  .document-add-button { flex: 0 0 auto; padding: 8px 11px; border: 1px solid #dce3ed; border-radius: 8px; background: #fff; color: #526077; cursor: pointer; font: inherit; font-size: 11px; font-weight: 700; }
  .document-add-button:hover:not(:disabled) { border-color: #b9c9df; background: #f5f8fc; }
  .document-add-button:disabled { cursor: not-allowed; opacity: .48; }
  .mutation-error { margin: 0; padding: 0 24px 14px; }
  .visually-hidden { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }

  @media (max-width: 600px) {
    .ask-playground { padding: 38px 14px; }
    .page-heading { align-items: flex-start; }
    .page-description { max-width: 33ch; font-size: 14px; }
    .lesson-badge { padding: 7px 9px; font-size: 10px; }
    .pane-header { flex-wrap: wrap; padding: 16px; }
    .status-pill { margin-left: 52px; }
    .conversation { min-height: 220px; padding: 20px 16px; }
    .ask-form { padding: 18px 16px; }
    .pane-footer { padding: 12px 16px; }
    .footer-divider { display: none; }
    .document-heading { align-items: flex-start; flex-direction: column; padding: 18px 16px; }
    .document-select-label, .document-select-label select { width: 100%; }
    .document-result { padding: 16px; }
    .document-actions { align-items: stretch; flex-direction: column; padding: 12px 16px; }
    .document-create-form { flex-direction: column; }
    .document-create-form input, .document-create-form select { width: 100%; }
    .stream-output { padding: 16px; }
    .mutation-error { padding: 0 16px 14px; }
  }
`;
