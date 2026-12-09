import { lazy, Suspense, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, Navigate, Outlet, useLocation, useNavigate, type RouteObject } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth/AuthProvider";

const ChatPage = lazy(() => import("./pages/ChatPage"));
const DocumentsPage = lazy(() => import("./pages/DocumentsPage"));
const DocumentPage = lazy(() => import("./pages/DocumentPage"));

function PageLoading() { return <p className="route-loading" role="status">Loading page…</p>; }

function AppShell() {
  const location = useLocation();
  const heading = useRef<HTMLHeadingElement>(null);
  const { token, signOut } = useAuth();
  useEffect(() => { heading.current?.focus(); }, [location.pathname]);
  return <div className="app-shell">
    <a className="skip-link" href="#main-content">Skip to content</a>
    <header className="app-header">
      <Link className="app-brand" to="/">Atlas Copilot</Link>
      <nav aria-label="Main navigation">
        <Link to="/documents">Documents</Link>
        <Link to="/chat" onMouseEnter={() => import("./pages/ChatPage")} onFocus={() => import("./pages/ChatPage")}>Chat</Link>
      </nav>
      <div className="auth-actions">{token ? <><span>Signed in</span><button type="button" onClick={signOut}>Sign out</button></> : <Link to="/login">Sign in</Link>}</div>
    </header>
    <main id="main-content" className="route-main">
      <h1 ref={heading} tabIndex={-1} className="route-heading">{location.pathname.startsWith("/documents/") ? "Document details" : location.pathname === "/documents" ? "Documents" : location.pathname === "/chat" ? "Atlas chat" : location.pathname === "/login" ? "Sign in" : "Atlas workspace"}</h1>
      <Suspense fallback={<PageLoading />}><Outlet /></Suspense>
    </main>
  </div>;
}

function RequireAuth() {
  const { token } = useAuth();
  const location = useLocation();
  return token ? <Outlet /> : <Navigate to="/login" replace state={{ from: location }} />;
}

function HomePage() {
  return <section className="route-card"><h2>Welcome to Atlas</h2><p>Browse support documents or sign in to use the protected chat workspace.</p><p><Link to="/documents">Browse documents</Link> · <Link to="/chat">Open chat</Link></p></section>;
}

function LoginPage() {
  const { signIn } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const from = (location.state as { from?: { pathname?: string } } | null)?.from?.pathname ?? "/";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSubmitting(true);
    const data = new FormData(event.currentTarget);
    try {
      await signIn(String(data.get("username") ?? ""), String(data.get("password") ?? ""));
      navigate(from, { replace: true });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Sign-in failed.");
    } finally {
      setSubmitting(false);
    }
  }

  return <form className="route-card login-form" onSubmit={submit}>
    <p>Sign in with the backend credentials configured in your environment.</p>
    <label htmlFor="username">Username</label><input id="username" name="username" autoComplete="username" required />
    <label htmlFor="password">Password</label><input id="password" name="password" type="password" autoComplete="current-password" required />
    {error && <p role="alert" className="document-error">{error}</p>}
    <button type="submit" disabled={submitting}>{submitting ? "Signing in…" : "Sign in"}</button>
  </form>;
}

function NotFound() { return <section className="route-card"><h2>Page not found</h2><Link to="/">Return home</Link></section>; }

export const routeObjects: RouteObject[] = [{ path: "/", element: <AuthProvider><AppShell /></AuthProvider>, children: [
  { index: true, element: <HomePage /> },
  { path: "login", element: <LoginPage /> },
  { path: "documents", element: <DocumentsPage /> },
  { path: "documents/:docId", element: <DocumentPage /> },
  { element: <RequireAuth />, children: [{ path: "chat", element: <ChatPage /> }] },
  { path: "*", element: <NotFound /> },
]}];
