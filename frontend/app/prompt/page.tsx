"use client";

import { useEffect, useRef, useState } from "react";
import Image from "next/image";
import { useRouter } from "next/navigation";
import {
  Check,
  ChevronDownIcon,
  Copy,
  LoaderCircle,
  Send,
  WandSparkles,
} from "lucide-react";

const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8001"
).replace(/\/$/, "");

type Role = "user" | "assistant";

type ChatMsg = {
  id: string;
  role: Role;
  content: string;
};

function uid() {
  return Math.random().toString(36).slice(2) + Date.now().toString(36);
}

async function copyText(text: string) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }

  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.focus();
  textarea.select();
  document.execCommand("copy");
  textarea.remove();
}

async function readErrorBody(res: Response) {
  try {
    const data = await res.json();
    if (typeof data?.error === "string") return data.error;
    if (typeof data?.detail === "string") return data.detail;
    return JSON.stringify(data, null, 2);
  } catch {
    try {
      return await res.text();
    } catch {
      return `${res.status} ${res.statusText}`;
    }
  }
}

export default function PromptPage() {
  const router = useRouter();

  const [message, setMessage] = useState("");
  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [isSending, setIsSending] = useState(false);
  const [isMenuOpen, setIsMenuOpen] = useState(false);
  const [latestPrompt, setLatestPrompt] = useState("");
  const [copied, setCopied] = useState(false);

  const chatRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const resizeTextarea = (value: string) => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  };

  useEffect(() => {
    const el = chatRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [messages]);

  const handleChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const next = e.target.value;
    setMessage(next);
    resizeTextarea(next);
  };

  async function send() {
    const trimmed = message.trim();
    if (!trimmed || isSending) return;

    setIsSending(true);
    setCopied(false);

    const userMsg: ChatMsg = {
      id: uid(),
      role: "user",
      content: trimmed,
    };

    const assistantId = uid();
    const assistantMsg: ChatMsg = {
      id: assistantId,
      role: "assistant",
      content: "✍️ Refining your prompt…\n",
    };

    setMessages((prev) => [...prev, userMsg, assistantMsg]);
    setMessage("");

    requestAnimationFrame(() => {
      if (textareaRef.current) {
        textareaRef.current.style.height = "auto";
      }
    });

    try {
      const res = await fetch(`${API_BASE}/prompt_stream`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ message: trimmed }),
      });

      if (!res.ok || !res.body) {
        const errText = await readErrorBody(res);
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? {
                  ...m,
                  content: `❌ Prompt refinement failed.\n\n${errText}`,
                }
              : m,
          ),
        );
        return;
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let fullText = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        fullText += decoder.decode(value, { stream: true });

        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId ? { ...m, content: fullText } : m,
          ),
        );
      }

      setLatestPrompt(fullText);
    } catch (error) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId
            ? {
                ...m,
                content: `❌ Request failed.\n\n${
                  error instanceof Error ? error.message : String(error)
                }`,
              }
            : m,
        ),
      );
    } finally {
      setIsSending(false);
    }
  }

  async function handleCopy() {
    if (!latestPrompt.trim()) return;

    try {
      await copyText(latestPrompt);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  }

  function sendToBuilder() {
    if (!latestPrompt.trim()) return;
    localStorage.setItem("phanes_prompt", latestPrompt);
    router.push("/");
  }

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

          <div className="rounded-full border border-white/10 bg-white/5 px-3 py-1.5 text-xs text-white/70">
            Refine rough app ideas into stronger build prompts
          </div>
        </header>

        <main className="grid flex-1 gap-4 py-4 lg:grid-cols-[320px_minmax(0,1fr)]">
          <aside className="rounded-3xl border border-white/10 bg-white/[0.03] p-4">
            <h1 className="text-2xl font-semibold">Prompt Studio</h1>
            <p className="mt-2 text-sm text-white/70">
              Describe the thing you want to build. This page turns it into a
              tighter prompt for the generator, including web apps, browser games,
              API starters, and simple tools.
            </p>

            <div className="mt-6 space-y-3">
              <HelperCard
                title="Good input"
                body="“Build a meal planner for two people with a grocery list and local storage.”"
              />
              <HelperCard
                title="What comes out"
                body="A more concrete build-ready prompt you can push into Builder Console for apps, sites, tools, or games."
              />
              <HelperCard
                title="Best workflow"
                body="Refine here, then use the wand button to send it straight into the builder."
              />
            </div>

            <div className="mt-6 flex flex-col gap-2">
              <button
                onClick={handleCopy}
                disabled={!latestPrompt.trim()}
                className="inline-flex items-center justify-center gap-2 rounded-2xl border border-white/15 bg-white/5 px-4 py-3 font-medium transition hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-40"
              >
                {copied ? <Check className="h-5 w-5" /> : <Copy className="h-5 w-5" />}
                {copied ? "Copied" : "Copy refined prompt"}
              </button>

              <button
                onClick={sendToBuilder}
                disabled={!latestPrompt.trim()}
                className="inline-flex items-center justify-center gap-2 rounded-2xl bg-[#ff7f11] px-4 py-3 font-semibold text-white transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
              >
                <WandSparkles className="h-5 w-5" />
                Send to Builder Console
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
                    <h2 className="text-xl font-semibold">Start with the rough idea</h2>
                    <p className="mt-3 text-sm leading-6 text-white/70">
                      Example:
                      <br />
                      “I want a nutrition tracker that feels simple and works
                      offline.”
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
              <div className="flex items-end gap-3 rounded-3xl border border-white/10 bg-white/5 px-4 py-3">
                <textarea
                  ref={textareaRef}
                  rows={1}
                  value={message}
                  onChange={handleChange}
                  disabled={isSending}
                  placeholder={
                    isSending
                      ? "Refining your prompt…"
                      : "Describe what you want to build…"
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
                  aria-label="Refine prompt"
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

function HelperCard({ title, body }: { title: string; body: string }) {
  return (
    <div className="rounded-2xl border border-white/10 bg-white/[0.03] p-3">
      <p className="text-xs font-semibold uppercase tracking-[0.16em] text-white/50">
        {title}
      </p>
      <p className="mt-2 text-sm leading-6 text-white/80">{body}</p>
    </div>
  );
}

function Bubble({ role, text }: { role: Role; text: string }) {
  const isUser = role === "user";

  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
      <div
        className={`rounded-3xl border px-4 py-3 text-sm leading-7 whitespace-pre-wrap ${
          isUser
            ? "max-w-[75%] border-orange-300/20 bg-[#ff7f11] text-white"
            : "w-full border-white/0 bg-transparent text-white"
        }`}
      >
        {text}
      </div>
    </div>
  );
}