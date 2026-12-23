import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { SignIn, SignUp, UserButton, useAuth } from "@clerk/react";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

type StaffUser = { id: string; name: string; email: string; role: "admin" | "assistant" };
type Citation = {
  source_id: string;
  title: string;
  authority_office: string;
  effective_date: string;
  excerpt: string;
};
type AskResult = {
  answer: string;
  evidence_status: string;
  escalation_reason: string | null;
  escalated: boolean;
  confidence_score: number;
  confidence_status: string;
  citations: Citation[];
  conversation_id: string | null;
  next_step: "answer" | "clarify" | "confirm_question" | "complete";
};
type ChatMessage = { role: "vera" | "student"; text: string; citations?: Citation[]; status?: string };
type Document = {
  id: string;
  title: string;
  authority_office: string;
  source_type: string;
  status: string;
  publication_date?: string | null;
  effective_date: string;
  expiry_date: string | null;
  review_due_date: string | null;
  review_interval_days: number | null;
  pending_content?: string | null;
  authored_by?: string;
  linked_question_id?: string | null;
  is_review_overdue?: boolean;
};
type PendingQuestion = {
  id: string;
  query_text: string;
  evidence_status: string;
  escalation_reason: string | null;
  created_at: string;
  pending_answer_document_id: string | null;
};

async function api<T>(path: string, token?: string | null, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && typeof init.body === "string" && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  const payload = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    const detail = payload?.detail;
    throw new Error(typeof detail === "string" ? detail : `Request failed (${response.status})`);
  }
  return payload as T;
}

function App() {
  const { isLoaded, isSignedIn, getToken } = useAuth();
  const [screen, setScreen] = useState<"student" | "staff">("student");
  const [staff, setStaff] = useState<StaffUser | null>(null);
  const [staffError, setStaffError] = useState("");
  const [staffLoading, setStaffLoading] = useState(false);
  const [authView, setAuthView] = useState<"sign-in" | "sign-up">(
    new URLSearchParams(window.location.search).get("clerk") === "signup" ? "sign-up" : "sign-in",
  );

  const loadStaff = useCallback(async () => {
    if (!isLoaded || !isSignedIn) {
      setStaff(null);
      setStaffError("");
      return;
    }
    setStaffLoading(true);
    setStaffError("");
    try {
      const token = await getToken();
      const profile = await api<StaffUser>("/admin/auth/me", token);
      setStaff(profile);
    } catch (error) {
      setStaff(null);
      setStaffError(error instanceof Error ? error.message : "Could not load staff profile");
    } finally {
      setStaffLoading(false);
    }
  }, [getToken, isLoaded, isSignedIn]);

  useEffect(() => { void loadStaff(); }, [loadStaff]);

  return (
    <div className="app-shell">
      <header className="topbar">
        <button className="brand" onClick={() => setScreen("student")} aria-label="Vera home">
          <span className="brand-mark">v</span>
          <span>vera<span className="brand-period">.</span></span>
        </button>
        <nav className="main-nav" aria-label="Main navigation">
          <button className={screen === "student" ? "nav-link active" : "nav-link"} onClick={() => setScreen("student")}>Ask Vera</button>
          <button className={screen === "staff" ? "nav-link active" : "nav-link"} onClick={() => setScreen("staff")}>Staff workspace</button>
        </nav>
        <div className="topbar-right">
          {isSignedIn && <span className="staff-label">Staff access</span>}
          {isSignedIn && <UserButton />}
        </div>
      </header>

      {screen === "student" ? <StudentChat /> : (
        <main className="staff-page">
          <div className="staff-intro">
            <div><p className="eyebrow">VERA STAFF</p><h1>Knowledge workspace</h1><p>Keep trusted guidance current and help students get reliable answers.</p></div>
            {staff && <span className={`role-pill ${staff.role}`}>{staff.role}</span>}
          </div>
          {!isLoaded || staffLoading ? <div className="panel loading-panel">Checking your staff access…</div> : null}
          {!isSignedIn && isLoaded && <div className="sign-in-layout"><div className="sign-in-copy"><span className="icon-orb">✦</span><h2>{authView === "sign-in" ? "Welcome back" : "Accept your invitation"}</h2><p>{authView === "sign-in" ? "Sign in with your Vera staff account to answer questions and manage approved information." : "Create your staff sign-in using the email address that received your Vera invitation."}</p><div className="auth-switch"><button className={authView === "sign-in" ? "active" : ""} onClick={() => setAuthView("sign-in")}>Sign in</button><button className={authView === "sign-up" ? "active" : ""} onClick={() => setAuthView("sign-up")}>Accept invite</button></div></div>{authView === "sign-in" ? <SignIn routing="hash" /> : <SignUp routing="hash" />}</div>}
          {isSignedIn && !staffLoading && staffError && <div className="panel access-panel"><span className="warning-icon">!</span><div><h2>Staff access isn’t set up yet</h2><p>{staffError}. Ask a Vera administrator to invite you using this email address.</p></div></div>}
          {isSignedIn && staff && <StaffWorkspace staff={staff} getToken={getToken} />}
        </main>
      )}
      <footer className="site-footer"><span>Vera · Trusted answers, grounded in approved information</span><a href={`${API_BASE}/docs`} target="_blank" rel="noreferrer">API status and docs ↗</a></footer>
    </div>
  );
}

function StudentChat() {
  const [messages, setMessages] = useState<ChatMessage[]>([
    { role: "vera", text: "Hello, I’m Vera. Ask me about university policies, procedures, fees, or courses. I’ll cite approved sources when I answer." },
  ]);
  const [question, setQuestion] = useState("");
  const [contact, setContact] = useState("");
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [nextStep, setNextStep] = useState<AskResult["next_step"] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [messages, busy]);

  const submit = async (event?: FormEvent, override?: "yes" | "no") => {
    event?.preventDefault();
    const text = question.trim();
    if (!override && !text) return;
    setBusy(true); setError("");
    if (!override) {
      setMessages((items) => [...items, { role: "student", text }]);
      setQuestion("");
    } else {
      setMessages((items) => [...items, { role: "student", text: override === "yes" ? "Yes, that’s what I meant." : "No, that’s not what I meant." }]);
    }
    let body: Record<string, string | null>;
    if (nextStep === "confirm_question" && conversationId && override) {
      body = { conversation_id: conversationId, question_confirmation: override };
    } else if (conversationId) {
      body = { conversation_id: conversationId, question: text };
    } else {
      body = { question: text, student_contact: contact.trim() || null };
    }
    try {
      const result = await api<AskResult>("/ask", null, { method: "POST", body: JSON.stringify(body) });
      setMessages((items) => [...items, { role: "vera", text: result.answer, citations: result.citations, status: result.evidence_status }]);
      setConversationId(result.conversation_id);
      setNextStep(result.next_step);
      if (result.next_step === "answer" || result.next_step === "complete") {
        setConversationId(null);
        setNextStep(null);
      }
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Something went wrong. Please try again.");
    } finally { setBusy(false); }
  };

  return (
    <main className="student-page">
      <section className="hero-copy"><div className="hero-kicker"><span className="pulse-dot" /> YOUR CAMPUS KNOWLEDGE ASSISTANT</div><h1>Good answers<br />start with <em>good sources.</em></h1><p>Ask about policies, courses, fees, and campus services. Vera answers from institution-approved information and shows where it came from.</p><div className="trust-line"><span>✓</span> Grounded in approved university information</div></section>
      <section className="chat-card" aria-label="Chat with Vera">
        <div className="chat-header"><div className="vera-avatar">v</div><div className="chat-title"><strong>Ask Vera</strong><span><i /> Ready to help</span></div><span className="secure-tag"><span>✦</span> Evidence-led</span></div>
        <label className="contact-row"><span>EMAIL FOR STAFF FOLLOW-UP <small>OPTIONAL</small></span><input type="email" value={contact} onChange={(event) => setContact(event.target.value)} placeholder="you@university.edu" /></label>
        <div className="chat-messages" aria-live="polite">
          {messages.map((message, index) => <div className={`message-row ${message.role}`} key={`${index}-${message.text.slice(0, 15)}`}>
            {message.role === "vera" && <div className="mini-avatar">v</div>}
            <div className="message-content"><div className="message-bubble">
              {message.role === "vera" ? <InlineMarkdown text={message.text} /> : message.text}
            </div>
              {message.citations?.map((citation) => <div className="citation-card" key={`${citation.source_id}-${citation.title}`}><div><b>{citation.source_id}</b><strong>{citation.title}</strong></div><p>{citation.excerpt}</p><small>{citation.authority_office} · Effective {citation.effective_date}</small></div>)}
            </div>
          </div>)}
          {nextStep === "confirm_question" && conversationId && !busy && <div className="confirm-actions"><button className="button button-dark" onClick={() => void submit(undefined, "yes")}>Yes, that’s right</button><button className="button button-outline" onClick={() => void submit(undefined, "no")}>No, let me correct it</button></div>}
          {busy && <div className="typing"><span /><span /><span /> Vera is checking approved sources</div>}
          <div ref={bottomRef} />
        </div>
        {error && <div className="inline-error">{error}</div>}
        <form className="composer" onSubmit={(event) => void submit(event)}><textarea value={question} onChange={(event) => setQuestion(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void submit(); } }} placeholder={nextStep === "clarify" ? "Add the details Vera asked for…" : "Ask a question about university information…"} rows={2} disabled={busy || nextStep === "confirm_question"} /><button className="send-button" disabled={busy || !question.trim() || nextStep === "confirm_question"} aria-label="Send question">↗</button></form>
        <div className="composer-hint">Press Enter to send · Shift + Enter for a new line</div>
      </section>
      <div className="student-note"><span>ⓘ</span> Vera uses approved university sources. If it can’t verify an answer, it will route the question to staff.</div>
    </main>
  );
}

function InlineMarkdown({ text }: { text: string }) {
  const pattern = /(\*\*[^*]+\*\*|__[^_]+__|\*[^*\n]+\*|_[^_\n]+_)/g;
  const parts: ReactNode[] = [];
  let cursor = 0;

  for (const match of text.matchAll(pattern)) {
    const token = match[0];
    const index = match.index ?? 0;
    if (index > cursor) parts.push(text.slice(cursor, index));

    const isBold = token.startsWith("**") || token.startsWith("__");
    const content = token.slice(isBold ? 2 : 1, isBold ? -2 : -1);
    parts.push(
      isBold
        ? <strong key={`${index}-bold`}>{content}</strong>
        : <em key={`${index}-italic`}>{content}</em>,
    );
    cursor = index + token.length;
  }

  if (cursor < text.length) parts.push(text.slice(cursor));
  return <>{parts}</>;
}

type StaffWorkspaceProps = { staff: StaffUser; getToken: () => Promise<string | null> };
function StaffWorkspace({ staff, getToken }: StaffWorkspaceProps) {
  const [section, setSection] = useState<"inbox" | "add" | "approvals" | "reviews" | "assistants">("inbox");
  const [refresh, setRefresh] = useState(0);
  const navigation = useMemo(() => [
    { id: "inbox" as const, label: "Question inbox", icon: "↗" },
    { id: "add" as const, label: "Add information", icon: "+" },
    ...(staff.role === "admin" ? [
      { id: "approvals" as const, label: "Approvals", icon: "✓" },
      { id: "reviews" as const, label: "Review dates", icon: "◷" },
      { id: "assistants" as const, label: "Assistants", icon: "♧" },
    ] : []),
  ], [staff.role]);

  return <div className="workspace-layout">
    <aside className="workspace-nav"><div className="workspace-nav-label">WORKSPACE</div>{navigation.map((item) => <button key={item.id} className={section === item.id ? "workspace-nav-item selected" : "workspace-nav-item"} onClick={() => setSection(item.id)}><span>{item.icon}</span>{item.label}</button>)}<div className="workspace-user"><div className="user-initial">{staff.name.slice(0, 1).toUpperCase()}</div><div><strong>{staff.name}</strong><small>{staff.role === "admin" ? "Administrator" : "Assistant"}</small></div></div></aside>
    <section className="workspace-main">
      {section === "inbox" && <QuestionInbox getToken={getToken} refresh={refresh} />}
      {section === "add" && <AddInformation staff={staff} getToken={getToken} onSaved={() => setRefresh((n) => n + 1)} />}
      {section === "approvals" && staff.role === "admin" && <Approvals getToken={getToken} refresh={refresh} onSaved={() => setRefresh((n) => n + 1)} />}
      {section === "reviews" && staff.role === "admin" && <Reviews getToken={getToken} refresh={refresh} />}
      {section === "assistants" && staff.role === "admin" && <Assistants getToken={getToken} />}
    </section>
  </div>;
}

function useStaffData<T>(path: string, getToken: () => Promise<string | null>, refresh: number) {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  useEffect(() => {
    let alive = true;
    setLoading(true); setError("");
    void getToken().then((token) => api<T>(path, token)).then((result) => { if (alive) setData(result); }).catch((err: unknown) => { if (alive) setError(err instanceof Error ? err.message : "Could not load data"); }).finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [getToken, path, refresh, reload]);
  return { data, loading, error, reload: () => setReload((n) => n + 1) };
}

function QuestionInbox({ getToken, refresh }: { getToken: () => Promise<string | null>; refresh: number }) {
  const { data, loading, error, reload } = useStaffData<PendingQuestion[]>("/admin/questions/unanswered", getToken, refresh);
  const [answering, setAnswering] = useState<string | null>(null);
  const [answer, setAnswer] = useState("");
  const [office, setOffice] = useState("");
  const [notice, setNotice] = useState("");
  const [working, setWorking] = useState(false);
  const sendAnswer = async (event: FormEvent, questionId: string) => {
    event.preventDefault(); setWorking(true); setNotice("");
    try {
      const token = await getToken();
      const result = await api<{ document_status: string }>(`/admin/questions/${questionId}/answer`, token, { method: "POST", body: JSON.stringify({ answer, authority_office: office }) });
      setNotice(result.document_status === "active" ? "Answer published and indexed." : "Answer submitted for admin approval.");
      setAnswering(null); setAnswer(""); reload();
    } catch (err) { setNotice(err instanceof Error ? err.message : "Could not submit the answer"); }
    finally { setWorking(false); }
  };
  return <><SectionHeading eyebrow="STAFF FOLLOW-UP" title="Question inbox" detail="Questions that Vera couldn’t answer from approved sources." action={<button className="button button-outline" onClick={reload}>↻ Refresh</button>} />
    {notice && <Notice>{notice}</Notice>}{error && <Notice error>{error}</Notice>}{loading && <EmptyState>Loading unanswered questions…</EmptyState>}
    {!loading && data?.length === 0 && <EmptyState>No unanswered questions right now. New escalations will appear here.</EmptyState>}
    <div className="item-list">{data?.map((item) => <article className="data-card" key={item.id}><div className="data-card-top"><span className="status-pill">Needs answer</span><time>{new Date(item.created_at).toLocaleString()}</time></div><h3>{item.query_text}</h3><div className="meta-line">{item.escalation_reason === "conflicting_evidence" ? "Approved sources conflict" : "No sufficient approved evidence"}{item.pending_answer_document_id && " · Answer awaiting approval"}</div>
      {item.pending_answer_document_id ? <p className="pending-answer-note">A staff answer is waiting for an administrator to review it.</p> : answering === item.id ? <form className="stack-form compact-form" onSubmit={(event) => void sendAnswer(event, item.id)}><label>Answer<textarea value={answer} onChange={(e) => setAnswer(e.target.value)} required rows={4} /></label><label>Authority office<input value={office} onChange={(e) => setOffice(e.target.value)} placeholder="e.g. Registrar’s Office" required /></label><div className="button-row"><button className="button button-dark" disabled={working}>{working ? "Submitting…" : "Submit answer"}</button><button type="button" className="button button-ghost" onClick={() => setAnswering(null)}>Cancel</button></div></form> : <button className="button button-dark answer-button" onClick={() => setAnswering(item.id)}>Write an answer <span>↗</span></button>}
    </article>)}</div></>;
}

function AddInformation({ staff, getToken, onSaved }: { staff: StaffUser; getToken: () => Promise<string | null>; onSaved: () => void }) {
  const [mode, setMode] = useState<"text" | "file">("text");
  const [title, setTitle] = useState(""); const [office, setOffice] = useState(""); const [content, setContent] = useState("");
  const [reviewDate, setReviewDate] = useState(""); const [reviewInterval, setReviewInterval] = useState("");
  const [effectiveDate, setEffectiveDate] = useState(""); const [expiryDate, setExpiryDate] = useState("");
  const [file, setFile] = useState<File | null>(null); const [busy, setBusy] = useState(false); const [notice, setNotice] = useState(""); const [error, setError] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault(); setBusy(true); setNotice(""); setError(false);
    try {
      const token = await getToken();
      const date_fields = { ...(effectiveDate ? { effective_date: effectiveDate } : {}), ...(expiryDate ? { expiry_date: expiryDate } : {}) };
      const review_fields = { ...(reviewDate ? { review_due_date: reviewDate } : {}), ...(reviewInterval ? { review_interval_days: Number(reviewInterval) } : {}) };
      if (mode === "text") {
        await api<Document>("/admin/content", token, { method: "POST", body: JSON.stringify({ title, authority_office: office, content, ...date_fields, ...review_fields }) });
      } else {
        if (!file) throw new Error("Choose a PDF or text file first.");
        const params = new URLSearchParams({ title, authority_office: office });
        Object.entries({ ...date_fields, ...review_fields }).forEach(([key, value]) => params.set(key, String(value)));
        await api<Document>(`/admin/content/upload?${params}`, token, { method: "POST", headers: { "X-Filename": file.name, "Content-Type": file.type || "application/octet-stream" }, body: file });
      }
      setNotice(staff.role === "admin" ? "Information published and indexed successfully." : "Information sent to an admin for approval.");
      setTitle(""); setOffice(""); setContent(""); setFile(null); setReviewDate(""); setReviewInterval(""); setEffectiveDate(""); setExpiryDate(""); onSaved();
    } catch (err) { setNotice(err instanceof Error ? err.message : "Could not submit information"); setError(true); }
    finally { setBusy(false); }
  };
  return <><SectionHeading eyebrow="KNOWLEDGE BASE" title="Add information" detail="Share an approved source or submit content for review." />
    <div className="form-card"><div className="segmented"><button className={mode === "text" ? "chosen" : ""} onClick={() => setMode("text")}>Write content</button><button className={mode === "file" ? "chosen" : ""} onClick={() => setMode("file")}>Upload PDF or TXT</button></div>
      <form className="stack-form" onSubmit={(event) => void submit(event)}><div className="form-grid"><label>Document title<input value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={500} placeholder="e.g. Examination regulations 2026–27" /></label><label>Authority office<input value={office} onChange={(e) => setOffice(e.target.value)} required maxLength={200} placeholder="e.g. Examinations Office" /></label></div>
        {mode === "text" ? <label>Approved information<textarea value={content} onChange={(e) => setContent(e.target.value)} required rows={9} placeholder="Write the exact guidance students should rely on…" /></label> : <label className="upload-box"><span className="upload-icon">↑</span><strong>{file ? file.name : "Choose a PDF or UTF-8 text file"}</strong><small>Maximum size 10 MB</small><input type="file" accept=".pdf,.txt,application/pdf,text/plain" onChange={(e) => setFile(e.target.files?.[0] ?? null)} required /></label>}
        <div className="form-subheading">Document dates <span>Leave blank to use the defaults where available.</span></div><div className="form-grid"><label>Effective on<input type="date" value={effectiveDate} onChange={(e) => setEffectiveDate(e.target.value)} /></label><label>Expires on<input type="date" value={expiryDate} onChange={(e) => setExpiryDate(e.target.value)} /></label></div>
        <div className="form-subheading">Review schedule <span>Staff answers default to 90 days; other documents default to 365.</span></div><div className="form-grid"><label>Review by<input type="date" value={reviewDate} onChange={(e) => setReviewDate(e.target.value)} /></label><label>Repeat review after (days)<input type="number" min={1} max={3650} value={reviewInterval} onChange={(e) => setReviewInterval(e.target.value)} placeholder="365" /></label></div>
        {notice && <Notice error={error}>{notice}</Notice>}<div className="submit-line"><button className="button button-dark" disabled={busy}>{busy ? "Saving…" : staff.role === "admin" ? "Publish information" : "Submit for approval"}<span>↗</span></button><p>{staff.role === "admin" ? "Published content becomes searchable by Vera." : "An administrator must approve it before students can find it."}</p></div>
      </form>
    </div></>;
}

function Approvals({ getToken, refresh, onSaved }: { getToken: () => Promise<string | null>; refresh: number; onSaved: () => void }) {
  const { data, loading, error, reload } = useStaffData<Document[]>("/admin/content/pending", getToken, refresh);
  const [editing, setEditing] = useState<Record<string, { review_due_date: string; review_interval_days: string }>>({}); const [notice, setNotice] = useState("");
  const update = (id: string, field: "review_due_date" | "review_interval_days", value: string) => setEditing((old) => ({ ...old, [id]: { review_due_date: old[id]?.review_due_date || "", review_interval_days: old[id]?.review_interval_days || "", [field]: value } }));
  const approve = async (doc: Document) => {
    setNotice("");
    try {
      const fields = editing[doc.id]; const payload = { ...(fields?.review_due_date ? { review_due_date: fields.review_due_date } : {}), ...(fields?.review_interval_days ? { review_interval_days: Number(fields.review_interval_days) } : {}) };
      const token = await getToken(); await api(`/admin/content/${doc.id}/approve`, token, { method: "POST", body: JSON.stringify(payload) });
      setNotice(`“${doc.title}” approved and indexed.`); reload(); onSaved();
    } catch (err) { setNotice(err instanceof Error ? err.message : "Approval failed"); }
  };
  const reject = async (doc: Document) => { if (!window.confirm(`Reject “${doc.title}”?`)) return; try { const token = await getToken(); await api(`/admin/content/${doc.id}/reject`, token, { method: "POST" }); reload(); onSaved(); } catch (err) { setNotice(err instanceof Error ? err.message : "Rejection failed"); } };
  return <><SectionHeading eyebrow="ADMIN REVIEW" title="Pending approvals" detail="Review assistant submissions before they become searchable." action={<button className="button button-outline" onClick={reload}>↻ Refresh</button>} />{notice && <Notice>{notice}</Notice>}{error && <Notice error>{error}</Notice>}{loading && <EmptyState>Loading submissions…</EmptyState>}{!loading && data?.length === 0 && <EmptyState>No documents are waiting for approval.</EmptyState>}
    <div className="item-list">{data?.map((doc) => <article className="data-card" key={doc.id}><div className="data-card-top"><span className="status-pill amber">Pending review</span><span>{doc.source_type === "uploaded" ? "File upload" : "Typed content"}</span></div><h3>{doc.title}</h3><div className="meta-line">{doc.authority_office} · Effective {doc.effective_date}</div><div className="pending-excerpt">{doc.pending_content || "Text is being extracted from the uploaded document."}</div><div className="form-grid review-inputs"><label>Review by<input type="date" value={editing[doc.id]?.review_due_date ?? ""} onChange={(e) => update(doc.id, "review_due_date", e.target.value)} /></label><label>Review interval (days)<input type="number" min={1} max={3650} value={editing[doc.id]?.review_interval_days ?? ""} onChange={(e) => update(doc.id, "review_interval_days", e.target.value)} placeholder="365" /></label></div><div className="button-row"><button className="button button-dark" onClick={() => void approve(doc)}>Approve and publish</button><button className="button button-danger" onClick={() => void reject(doc)}>Reject</button></div></article>)}</div></>;
}

function Reviews({ getToken, refresh }: { getToken: () => Promise<string | null>; refresh: number }) {
  const { data, loading, error, reload } = useStaffData<Document[]>("/admin/content/review-due?within_days=30", getToken, refresh);
  const [notice, setNotice] = useState(""); const [dueDates, setDueDates] = useState<Record<string, string>>({});
  const review = async (doc: Document, decision: "confirm" | "withdraw") => {
    if (decision === "withdraw" && !window.confirm(`Withdraw “${doc.title}” from Vera’s answers?`)) return;
    setNotice("");
    try { const token = await getToken(); await api(`/admin/content/${doc.id}/review`, token, { method: "POST", body: JSON.stringify({ decision, ...(dueDates[doc.id] ? { review_due_date: dueDates[doc.id] } : {}) }) }); setNotice(decision === "confirm" ? `“${doc.title}” confirmed and its review date updated.` : `“${doc.title}” withdrawn.`); reload(); }
    catch (err) { setNotice(err instanceof Error ? err.message : "Review action failed"); }
  };
  return <><SectionHeading eyebrow="CONTENT FRESHNESS" title="Review dates" detail="Active information due for review in the next 30 days or already overdue." action={<button className="button button-outline" onClick={reload}>↻ Refresh</button>} />{notice && <Notice>{notice}</Notice>}{error && <Notice error>{error}</Notice>}{loading && <EmptyState>Loading documents…</EmptyState>}{!loading && data?.length === 0 && <EmptyState>Nothing is due for review. All active information is within its review window.</EmptyState>}<div className="item-list">{data?.map((doc) => <article className="data-card" key={doc.id}><div className="data-card-top"><span className={doc.is_review_overdue ? "status-pill red" : "status-pill amber"}>{doc.is_review_overdue ? "Overdue" : "Due soon"}</span><span>Review by {doc.review_due_date || "date missing"}</span></div><h3>{doc.title}</h3><div className="meta-line">{doc.authority_office} · {doc.review_interval_days} day cycle</div><div className="form-grid review-inputs"><label>Set next review date<input type="date" value={dueDates[doc.id] || ""} onChange={(e) => setDueDates((x) => ({ ...x, [doc.id]: e.target.value }))} /></label><div className="review-buttons"><button className="button button-dark" onClick={() => void review(doc, "confirm")}>Confirm current</button><button className="button button-danger" onClick={() => void review(doc, "withdraw")}>Withdraw</button></div></div></article>)}</div></>;
}

function Assistants({ getToken }: { getToken: () => Promise<string | null> }) {
  const [name, setName] = useState(""); const [email, setEmail] = useState(""); const [busy, setBusy] = useState(false); const [notice, setNotice] = useState(""); const [error, setError] = useState(false);
  const invite = async (event: FormEvent) => { event.preventDefault(); setBusy(true); setNotice(""); setError(false); try { const token = await getToken(); await api("/admin/users", token, { method: "POST", body: JSON.stringify({ name, email }) }); setNotice(`Invitation sent to ${email}. They can sign in after accepting it.`); setName(""); setEmail(""); } catch (err) { setNotice(err instanceof Error ? err.message : "Could not send invitation"); setError(true); } finally { setBusy(false); } };
  return <><SectionHeading eyebrow="TEAM ACCESS" title="Invite an assistant" detail="Invite a staff member to add information and answer escalated questions." /><div className="form-card invite-card"><div className="invite-art">♧</div><h2>Grow your knowledge team</h2><p>Assistants can submit content and respond to student questions. An administrator reviews all content before it becomes searchable.</p><form className="stack-form" onSubmit={(e) => void invite(e)}><label>Full name<input value={name} onChange={(e) => setName(e.target.value)} required maxLength={200} /></label><label>University email<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></label>{notice && <Notice error={error}>{notice}</Notice>}<button className="button button-dark" disabled={busy}>{busy ? "Sending invitation…" : "Send Clerk invitation"}<span>↗</span></button></form></div></>;
}

function SectionHeading({ eyebrow, title, detail, action }: { eyebrow: string; title: string; detail: string; action?: ReactNode }) {
  return <div className="section-heading"><div><p className="eyebrow">{eyebrow}</p><h2>{title}</h2><p>{detail}</p></div>{action}</div>;
}
function Notice({ children, error = false }: { children: ReactNode; error?: boolean }) { return <div className={error ? "notice error-notice" : "notice"}>{error ? "!" : "✓"}<span>{children}</span></div>; }
function EmptyState({ children }: { children: ReactNode }) { return <div className="empty-state"><span>✦</span><p>{children}</p></div>; }

export default App;
