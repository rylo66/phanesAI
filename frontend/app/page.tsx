"use client";

import { useEffect, useRef, useState } from "react";
import Image from "next/image";
import { useRouter } from "next/navigation";
import {
  ChevronDownIcon,
  FolderArchive,
  LoaderCircle,
  Plus,
  Send,
  Trash2,
} from "lucide-react";

const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8001"
).replace(/\/$/, "");

type Role = "user" | "assistant" | "system";

type ChatMsg = {
  id: string;
  role: Role;
  content: string;
};

type ServiceStatus = "online" | "offline" | "busy" | "idle";

function uid() {
  return Math.random().toString(36).slice(2) + Date.now().toString(36);
}

function prettyJson(value: unknown) {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function parseFilename(contentDisposition: string | null) {
  if (!contentDisposition) return "phanes-project.zip";

  const utf8Match = contentDisposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match?.[1]) {
    return decodeURIComponent(utf8Match[1]);
  }

  const plainMatch = contentDisposition.match(/filename="?([^"]+)"?/i);
  if (plainMatch?.[1]) {
    return plainMatch[1];
  }

  return "phanes-project.zip";
}

function describeExportMode(mode: string | null, note: string | null) {
  if (!mode) return null;

  if (mode === "model-strict") {
    return "✅ Export passed strict validation.";
  }

  if (mode === "model-soft") {
    return note || "⚠️ Export passed structural validation and skipped blocking runtime build checks.";
  }

  if (mode === "template-strict" || mode === "template-soft") {
    return note || "🧩 Export used a starter template fallback to keep ZIP generation moving.";
  }

  return note || `ℹ️ Export mode: ${mode}`;
}

async function readErrorBody(res: Response) {
  try {
    const data = await res.json();
    const parts: string[] = [];

    if (typeof data?.error === "string") {
      parts.push(data.error);
    }

    if (typeof data?.stage === "string") {
      parts.push(`Stage: ${data.stage}`);
    }

    if (typeof data?.attempts === "number") {
      parts.push(`Attempts: ${data.attempts}`);
    }

    if (data?.validation?.errors?.length) {
      parts.push(
        "Validation errors:\n" +
          data.validation.errors.map((x: string) => `- ${x}`).join("\n"),
      );
    }

    if (data?.validation?.warnings?.length) {
      parts.push(
        "Warnings:\n" +
          data.validation.warnings.map((x: string) => `- ${x}`).join("\n"),
      );
    }

    if (data?.validation?.checks?.length) {
      parts.push(
        "Checks completed:\n" +
          data.validation.checks.map((x: string) => `- ${x}`).join("\n"),
      );
    }

    if (typeof data?.detail === "string" && data.detail.trim()) {
      parts.push(data.detail);
    }

    if (typeof data?.stderr === "string" && data.stderr.trim()) {
      parts.push(`stderr:\n${data.stderr}`);
    }

    if (typeof data?.stdout === "string" && data.stdout.trim()) {
      parts.push(`stdout:\n${data.stdout}`);
    }

    if (data?.details) {
      parts.push(prettyJson(data.details));
    }

    return parts.filter(Boolean).join("\n\n") || prettyJson(data);
  } catch {
    try {
      return await res.text();
    } catch {
      return `${res.status} ${res.statusText}`;
    }
  }
}

export default function Home() {
  const router = useRouter();

  const [isMenuOpen, setIsMenuOpen] = useState(false);
  const [message, setMessage] = useState("");
  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [isSending, setIsSending] = useState(false);
  const [isExporting, setIsExporting] = useState(false);
  const [lastSubmittedMessage, setLastSubmittedMessage] = useState("");
  const [lastRunFile, setLastRunFile] = useState("");
  const [backendOnline, setBackendOnline] = useState(false);
  const [healthMessage, setHealthMessage] = useState("Checking backend…");
  const [isExpanded, setIsExpanded] = useState(false);

  const chatRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const resizeTextarea = (value: string) => {
    const el = textareaRef.current;
    if (!el) return;

    const maxHeight = 220;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, maxHeight)}px`;
    setIsExpanded(value.trim().length > 0 && el.scrollHeight > 44);
  };

  const pushMessage = (role: Role, content: string) => {
    setMessages((prev) => [...prev, { id: uid(), role, content }]);
  };

  const updateMessage = (id: string, updater: (current: string) => string) => {
    setMessages((prev) =>
      prev.map((msg) =>
        msg.id === id ? { ...msg, content: updater(msg.content) } : msg,
      ),
    );
  };

  const handleChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const next = e.target.value;
    setMessage(next);
    resizeTextarea(next);
  };

  useEffect(() => {
    const savedPrompt = localStorage.getItem("phanes_prompt");
    if (!savedPrompt) return;

    setMessage(savedPrompt);
    localStorage.removeItem("phanes_prompt");

    requestAnimationFrame(() => {
      resizeTextarea(savedPrompt);
      textareaRef.current?.focus();
    });
  }, []);

  useEffect(() => {
    const el = chatRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [messages]);

  useEffect(() => {
    let cancelled = false;

    const checkHealth = async () => {
      try {
        const res = await fetch(`${API_BASE}/health`, {
          cache: "no-store",
        });

        if (!cancelled) {
          setBackendOnline(res.ok);
          setHealthMessage(res.ok ? "Backend connected" : "Backend not ready");
        }
      } catch {
        if (!cancelled) {
          setBackendOnline(false);
          setHealthMessage("Backend offline");
        }
      }
    };

    void checkHealth();
    const interval = setInterval(() => {
      void checkHealth();
    }, 10000);

    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, []);

  async function send() {
    const trimmed = message.trim();
    if (!trimmed || isSending) return;

    setIsSending(true);
    setLastSubmittedMessage(trimmed);
    setLastRunFile("");

    const userId = uid();
    const assistantId = uid();

    setMessages((prev) => [
      ...prev,
      { id: userId, role: "user", content: trimmed },
      {
        id: assistantId,
        role: "assistant",
        content: "🧠 Starting Phanes run...\n",
      },
    ]);

    setMessage("");
    setIsExpanded(false);

    requestAnimationFrame(() => {
      if (textareaRef.current) {
        textareaRef.current.style.height = "auto";
      }
    });

    try {
      const res = await fetch(`${API_BASE}/orch_stream`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ message: trimmed }),
      });

      if (!res.ok || !res.body) {
        const errText = await readErrorBody(res);
        updateMessage(
          assistantId,
          () => `❌ Run failed before streaming started.\n\n${errText}`,
        );
        return;
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      const append = (text: string) => {
        updateMessage(assistantId, (current) => current + text);
      };

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });

        let newlineIndex = buffer.indexOf("\n");
        while (newlineIndex !== -1) {
          const line = buffer.slice(0, newlineIndex).trim();
          buffer = buffer.slice(newlineIndex + 1);

          if (line) {
            try {
              const payload = JSON.parse(line);
              const event = payload?.event;
              const data = payload?.data;

              if (event === "phase") {
                const label =
                  data?.name === "planning"
                    ? "\n🧭 Planning\n"
                    : data?.name === "research"
                      ? "\n🔎 Research\n"
                      : data?.name === "generate"
                        ? "\n🛠 Generate\n"
                        : data?.name === "verify"
                          ? "\n✅ Verify\n"
                          : `\n➡️ ${String(data?.name ?? "phase")}\n`;

                append(label);
              }

              if (event === "task_start") {
                append(
                  `• ${String(data?.agent ?? "agent").toUpperCase()} ${String(
                    data?.task_id ?? "",
                  )} — ${String(data?.title ?? "working")}\n`,
                );
              }

              if (event === "task_done") {
                const agent = String(data?.agent ?? "agent").toUpperCase();
                const taskId = String(data?.task_id ?? "");
                const status = String(data?.status ?? "unknown");

                if (status === "ok") {
                  append(`✔ ${agent} ${taskId} done\n`);
                  if (data?.output) {
                    append(`${String(data.output).trim()}\n`);
                  }
                } else if (status === "skipped") {
                  append(
                    `⏭ ${agent} ${taskId} skipped — ${String(
                      data?.reason ?? "no reason provided",
                    )}\n`,
                  );
                } else {
                  append(
                    `✖ ${agent} ${taskId} failed — ${String(
                      data?.error ?? "unknown error",
                    )}\n`,
                  );
                }
              }

              if (event === "error") {
                append(
                  `\n❌ Error in ${String(data?.where ?? "unknown")}: ${String(
                    data?.error ?? "unknown error",
                  )}\n`,
                );
              }

              if (event === "done") {
                if (typeof data?.run_file === "string") {
                  setLastRunFile(data.run_file);
                }
                append("\n🎁 Run complete.\n");
                append(`\nFinal result:\n${prettyJson(data)}\n`);
              }
            } catch {
              append(`${line}\n`);
            }
          }

          newlineIndex = buffer.indexOf("\n");
        }
      }
    } catch (error) {
      updateMessage(
        assistantId,
        () =>
          `❌ Request failed.\n\n${
            error instanceof Error ? error.message : String(error)
          }`,
      );
    } finally {
      setIsSending(false);
    }
  }

  async function downloadZip() {
    const promptToExport = lastSubmittedMessage || message.trim();
    if (!promptToExport || isExporting) return;

    setIsExporting(true);
    pushMessage("system", "📦 Creating export bundle…");

    try {
      const res = await fetch(`${API_BASE}/export_project`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ message: promptToExport, run_file: lastRunFile || undefined }),
      });

      if (!res.ok) {
        const errText = await readErrorBody(res);
        pushMessage("system", `❌ Export failed.\n\n${errText}`);
        return;
      }

      const blob = await res.blob();
      const filename = parseFilename(res.headers.get("content-disposition"));
      const exportMode = res.headers.get("x-phanes-export-mode");
      const exportNote = res.headers.get("x-phanes-export-note");
      const url = window.URL.createObjectURL(blob);

      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();

      window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);

      pushMessage("system", `✅ Export ready. Downloaded ${filename}`);
      const modeMessage = describeExportMode(exportMode, exportNote);
      if (modeMessage) {
        pushMessage("system", modeMessage);
      }
    } catch (error) {
      pushMessage(
        "system",
        `❌ Export request failed.\n\n${
          error instanceof Error ? error.message : String(error)
        }`,
      );
    } finally {
      setIsExporting(false);
    }
  }

  function clearSession() {
    setMessages([]);
    setLastSubmittedMessage("");
  }

  const orchestratorStatus: ServiceStatus = isSending
    ? "busy"
    : backendOnline
      ? "online"
      : "offline";

  const exportStatus: ServiceStatus = isExporting
    ? "busy"
    : backendOnline
      ? "idle"
      : "offline";

  return (
    <div className="min-h-dvh bg-black text-white">
      <div className="mx-auto flex min-h-dvh w-full max-w-7xl flex-col px-4 py-4">
        <header className="relative flex items-center justify-between gap-4 border-b border-white/10 pb-4">
          <div className="flex items-center gap-3">
            <Image
              src="/phanes.svg"
              alt="Phanes Logo"
              width={48}
              height={48}
              className="rounded-full"
            />

            <div className="relative">
              <button
                onClick={() => setIsMenuOpen((prev) => !prev)}
                className="flex items-center gap-2 rounded-xl px-3 py-2 text-left text-lg font-semibold hover:bg-white/10"
              >
                Phanes II
                <ChevronDownIcon className="h-4 w-4" />
              </button>

              {isMenuOpen && (
                <div className="absolute left-0 top-14 z-50 min-w-[220px] overflow-hidden rounded-2xl border border-white/10 bg-[#111] shadow-2xl">
                  <button
                    onClick={() => {
                      setIsMenuOpen(false);
                      router.push("/");
                    }}
                    className="block w-full px-4 py-3 text-left text-sm hover:bg-white/10"
                  >
                    Builder Console
                  </button>
                  <button
                    onClick={() => {
                      setIsMenuOpen(false);
                      router.push("/prompt");
                    }}
                    className="block w-full px-4 py-3 text-left text-sm hover:bg-white/10"
                  >
                    Prompt Studio
                  </button>
                </div>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <StatusPill label="Backend" status={backendOnline ? "online" : "offline"} />
            <StatusPill label="Orchestrator" status={orchestratorStatus} />
            <StatusPill label="Export" status={exportStatus} />
          </div>
        </header>

        <main className="grid flex-1 gap-4 py-4 lg:grid-cols-[320px_minmax(0,1fr)]">
          <aside className="rounded-3xl border border-white/10 bg-white/[0.03] p-4">
            <h1 className="text-2xl font-semibold">Builder Console</h1>
            <p className="mt-2 text-sm text-white/70">
              Send a build request, watch the planner/research/generator flow,
              then generate a ZIP for web apps, browser games, API starters, and more.
            </p>

            <div className="mt-6 space-y-3">
              <InfoCard
                title="Backend"
                body={healthMessage}
                tone={backendOnline ? "good" : "bad"}
              />
              <InfoCard
                title="Current target"
                body={
                  lastSubmittedMessage
                    ? "Export will regenerate a project from your last submitted build request, with a starter fallback if the model output needs recovery."
                    : "No build request has been submitted yet."
                }
                tone={lastSubmittedMessage ? "neutral" : "bad"}
              />
              <InfoCard
                title="Recommended flow"
                body="Use Prompt Studio first for a cleaner build spec, then return here and run/export for apps, sites, tools, or games."
                tone="neutral"
              />
            </div>

            <div className="mt-6 flex flex-col gap-2">
              <button
                onClick={downloadZip}
                disabled={
                  isSending || isExporting || !(lastSubmittedMessage || message.trim())
                }
                className="inline-flex items-center justify-center gap-2 rounded-2xl bg-[#ff7f11] px-4 py-3 font-semibold text-white transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
              >
                {isExporting ? (
                  <LoaderCircle className="h-5 w-5 animate-spin" />
                ) : (
                  <FolderArchive className="h-5 w-5" />
                )}
                {isExporting ? "Exporting…" : "Generate ZIP"}
              </button>

              <button
                onClick={clearSession}
                disabled={messages.length === 0}
                className="inline-flex items-center justify-center gap-2 rounded-2xl border border-white/15 bg-white/5 px-4 py-3 font-medium transition hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-40"
              >
                <Trash2 className="h-5 w-5" />
                Clear session
              </button>

              <button
                onClick={() => router.push("/prompt")}
                className="inline-flex items-center justify-center gap-2 rounded-2xl border border-white/15 bg-white/5 px-4 py-3 font-medium transition hover:bg-white/10"
              >
                <Plus className="h-5 w-5" />
                Open Prompt Studio
              </button>
            </div>
          </aside>

          <section className="flex min-h-[65vh] flex-col rounded-3xl border border-white/10 bg-white/[0.03]">
            <div
              ref={chatRef}
              className="flex-1 space-y-3 overflow-y-auto p-4 scrollbar-rounded"
            >
              {messages.length === 0 ? (
                <div className="flex h-full min-h-[420px] items-center justify-center">
                  <div className="max-w-xl rounded-3xl border border-dashed border-white/15 bg-white/[0.03] p-8 text-center">
                    <h2 className="text-xl font-semibold">Ready to build</h2>
                    <p className="mt-3 text-sm leading-6 text-white/70">
                      Try something like:
                      <br />
                      “Build a nutrition tracker with React + Vite and localStorage”
                      <br />
                      “Make a browser survival game with enemy waves”
                    </p>
                  </div>
                </div>
              ) : (
                messages.map((msg) => (
                  <Bubble key={msg.id} role={msg.role} text={msg.content} />
                ))
              )}
            </div>

            <div className="border-t border-white/10 p-4">
              <div
                className={`flex gap-3 rounded-3xl border border-white/10 bg-white/5 px-4 py-3 ${
                  isExpanded ? "items-end" : "items-center"
                }`}
              >
                <textarea
                  ref={textareaRef}
                  rows={1}
                  value={message}
                  onChange={handleChange}
                  disabled={isSending}
                  placeholder={
                    isSending
                      ? "Phanes is running…"
                      : "Describe the app, site, game, or tool you want to generate…"
                  }
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      void send();
                    }
                  }}
                  className="max-h-[220px] min-h-[28px] w-full resize-none bg-transparent text-sm text-white outline-none placeholder:text-white/40"
                />

                <button
                  onClick={() => void send()}
                  disabled={isSending || !message.trim()}
                  className="inline-flex h-11 w-11 items-center justify-center rounded-2xl bg-[#ff7f11] text-white transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
                  aria-label="Send"
                >
                  {isSending ? (
                    <LoaderCircle className="h-5 w-5 animate-spin" />
                  ) : (
                    <Send className="h-5 w-5" />
                  )}
                </button>
              </div>

              <p className="mt-3 text-xs text-white/50">
                Enter submits. Shift + Enter adds a new line.
              </p>
            </div>
          </section>
        </main>
      </div>
    </div>
  );
}

function StatusPill({
  label,
  status,
}: {
  label: string;
  status: ServiceStatus;
}) {
  const tone =
    status === "online"
      ? "bg-emerald-500"
      : status === "busy"
        ? "bg-amber-400"
        : status === "idle"
          ? "bg-sky-400"
          : "bg-rose-500";

  const text =
    status === "online"
      ? "online"
      : status === "busy"
        ? "busy"
        : status === "idle"
          ? "ready"
          : "offline";

  return (
    <div className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/5 px-3 py-1.5 text-xs text-white/80">
      <span className={`h-2.5 w-2.5 rounded-full ${tone}`} />
      <span className="font-medium">{label}</span>
      <span className="text-white/50">{text}</span>
    </div>
  );
}

function InfoCard({
  title,
  body,
  tone,
}: {
  title: string;
  body: string;
  tone: "good" | "bad" | "neutral";
}) {
  const borderTone =
    tone === "good"
      ? "border-emerald-500/30"
      : tone === "bad"
        ? "border-rose-500/30"
        : "border-white/10";

  return (
    <div className={`rounded-2xl border ${borderTone} bg-white/[0.03] p-3`}>
      <p className="text-xs font-semibold uppercase tracking-[0.16em] text-white/50">
        {title}
      </p>
      <p className="mt-2 text-sm leading-6 text-white/80">{body}</p>
    </div>
  );
}

function Bubble({ role, text }: { role: Role; text: string }) {
  const isUser = role === "user";
  const isSystem = role === "system";

  const bubbleClass = isUser
    ? "ml-auto max-w-[75%] border-orange-300/20 bg-[#ff7f11] text-white"
    : isSystem
      ? "w-full border-sky-400/20 bg-sky-500/10 text-sky-100"
      : "w-full border-white/0 bg-transparent text-white";

  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
      <div
        className={`rounded-3xl border px-4 py-3 text-sm leading-7 whitespace-pre-wrap ${bubbleClass}`}
      >
        {text}
      </div>
    </div>
  );
}