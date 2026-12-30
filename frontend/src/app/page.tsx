"use client";

import { useState, useRef, useEffect } from "react";
import {
  ShieldCheck,
  Eye,
  EyeOff,
  Globe,
  Wrench,
  Copy,
  Check,
  AlertTriangle,
  Loader2,
  ArrowRight,
  Terminal,
  Download,
  Camera,
  RotateCcw,
  KeyRound,
  XCircle,
  ChevronDown,
  ChevronUp,
} from "lucide-react";
import type {
  AgentRole,
  AuditEvent,
  AuditIssue,
  IssueCategory,
  Severity,
} from "@/types/audit";

const API_BASE = process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "";

const AGENT_META: Record<
  AgentRole,
  { label: string; desc: string; icon: typeof Globe; color: string }
> = {
  explorer: {
    label: "Explorer",
    desc: "Playwright crawl",
    icon: Globe,
    color: "text-sky-400 border-sky-500/30 bg-sky-500/10",
  },
  a11y: {
    label: "Accessibility",
    desc: "axe-core + Vision",
    icon: Eye,
    color: "text-violet-400 border-violet-500/30 bg-violet-500/10",
  },
  security: {
    label: "Security",
    desc: "Headers & cookies",
    icon: ShieldCheck,
    color: "text-emerald-400 border-emerald-500/30 bg-emerald-500/10",
  },
  fixer: {
    label: "Fixer",
    desc: "Code diff generator",
    icon: Wrench,
    color: "text-amber-400 border-amber-500/30 bg-amber-500/10",
  },
};

const SEVERITY_BADGE: Record<Severity, string> = {
  critical: "bg-red-500/15 text-red-400 border-red-500/30",
  high: "bg-orange-500/15 text-orange-400 border-orange-500/30",
  medium: "bg-yellow-500/15 text-yellow-400 border-yellow-500/30",
  low: "bg-zinc-500/15 text-zinc-300 border-zinc-500/30",
};

const EXAMPLE_URLS = [
  "https://example.com",
  "https://demo.owasp-juice.shop",
  "https://nextjs.org",
];

function scoreColor(score: number | null) {
  if (score === null) return "text-zinc-500";
  if (score >= 85) return "text-emerald-400";
  if (score >= 65) return "text-amber-400";
  return "text-red-400";
}

function scoreStroke(score: number | null) {
  if (score === null) return "#3f3f46";
  if (score >= 85) return "#34d399";
  if (score >= 65) return "#fbbf24";
  return "#f87171";
}

function useCountUp(target: number | null, durationMs = 850): number | null {
  const [display, setDisplay] = useState<number | null>(null);

  useEffect(() => {
    if (target === null) {
      const id = requestAnimationFrame(() => setDisplay(null));
      return () => cancelAnimationFrame(id);
    }
    let rafId = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / durationMs);
      const eased = 1 - Math.pow(1 - progress, 3);
      setDisplay(Math.round(target * eased));
      if (progress < 1) {
        rafId = requestAnimationFrame(tick);
      }
    };
    rafId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafId);
  }, [target, durationMs]);

  return target === null ? null : display ?? 0;
}

function ScoreGauge({
  label,
  icon: Icon,
  iconColor,
  score,
  running,
  failed,
}: {
  label: string;
  icon: typeof ShieldCheck;
  iconColor: string;
  score: number | null;
  running: boolean;
  failed: boolean;
}) {
  const animatedScore = useCountUp(failed ? null : score);
  const radius = 25;
  const circumference = 2 * Math.PI * radius;
  const pct = animatedScore !== null ? Math.max(0, Math.min(100, animatedScore)) : 0;
  const offset = circumference - (pct / 100) * circumference;

  return (
    <div className="relative overflow-hidden rounded-xl border border-zinc-800/90 bg-zinc-900/50 backdrop-blur-sm p-3.5 flex items-center justify-between gap-2 transition hover:border-zinc-700/80">
      {running && (
        <div className="pointer-events-none absolute inset-0 overflow-hidden">
          <div className="h-full w-1/2 bg-gradient-to-r from-transparent via-white/[0.04] to-transparent animate-shimmer" />
        </div>
      )}
      <div className="min-w-0">
        <div className="text-xs text-zinc-400 flex items-center gap-1.5">
          <Icon className={`w-3.5 h-3.5 shrink-0 ${iconColor}`} />
          <span className="truncate">{label}</span>
        </div>
        <div className={`text-2xl sm:text-3xl font-bold tracking-tight mt-1 ${scoreColor(score)}`}>
          {failed ? "N/A" : animatedScore !== null ? animatedScore : "--"}
          {!failed && <span className="text-[11px] font-normal text-zinc-500">/100</span>}
        </div>
      </div>

      <div className="relative h-14 w-14 shrink-0 flex items-center justify-center">
        <svg className="h-14 w-14 -rotate-90" viewBox="0 0 64 64" aria-hidden="true">
          <circle
            cx="32"
            cy="32"
            r={radius}
            fill="none"
            stroke="rgba(63,63,70,0.45)"
            strokeWidth="5"
          />
          {!failed && (
            <circle
              cx="32"
              cy="32"
              r={radius}
              fill="none"
              stroke={scoreStroke(score)}
              strokeWidth="5"
              strokeLinecap="round"
              strokeDasharray={circumference}
              strokeDashoffset={score === null ? circumference * 0.75 : offset}
              className={`transition-all duration-700 ease-out ${
                running && score === null ? "origin-center animate-spin-slow opacity-50" : ""
              }`}
              style={{
                filter:
                  score !== null
                    ? `drop-shadow(0 0 6px ${scoreStroke(score)}55)`
                    : undefined,
              }}
            />
          )}
        </svg>
        <span className="absolute text-[10px] font-mono text-zinc-400">
          {failed ? "ERR" : score !== null ? `${pct}%` : running ? "..." : "0%"}
        </span>
      </div>
    </div>
  );
}

function LensRadarGraphic({
  running,
  done,
  failed,
  activeAgents,
}: {
  running: boolean;
  done: boolean;
  failed: boolean;
  activeAgents: Record<AgentRole, boolean>;
}) {
  const activeCount = Object.values(activeAgents).filter(Boolean).length;
  const ringAccent = failed
    ? "rgba(248, 113, 113, 0.45)"
    : done
      ? "rgba(34, 211, 238, 0.55)"
      : running
        ? "rgba(56, 189, 248, 0.6)"
        : "rgba(168, 85, 247, 0.35)";

  return (
    <div
      className="relative hidden md:flex flex-col items-center justify-center shrink-0 select-none group"
      aria-hidden="true"
    >
      <div className="relative flex items-center justify-center h-44 w-44">
        {/* Dual-tone cyan + violet ambient halo */}
        <div
          className="absolute inset-3 rounded-full blur-2xl transition-colors duration-700"
          style={{ background: ringAccent }}
        />
        <svg viewBox="0 0 180 180" className="relative h-44 w-44 overflow-visible">
          <defs>
            <linearGradient id="radarSweep" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor={failed ? "#f87171" : "#22d3ee"} stopOpacity="0.55" />
              <stop offset="100%" stopColor="#a855f7" stopOpacity="0" />
            </linearGradient>
          </defs>

          {/* Outer dashed orbital ring */}
          <circle
            cx="90"
            cy="90"
            r="82"
            fill="none"
            stroke="rgba(34,211,238,0.22)"
            strokeWidth="1"
            strokeDasharray="4 7"
            className="origin-center animate-spin-slow"
          />

          {/* Middle telemetry arc ring */}
          <circle
            cx="90"
            cy="90"
            r="68"
            fill="none"
            stroke={ringAccent}
            strokeWidth="1.5"
            strokeDasharray="28 12 8 12"
            className="origin-center animate-spin-reverse-slow"
          />

          {/* Sweeping radar sector */}
          <g
            className={`origin-center ${running ? "animate-spin-slow" : "opacity-45"}`}
            style={{ animationDuration: running ? "2.8s" : "18s" }}
          >
            <path d="M90,90 L90,8 A82,82 0 0,1 161,49 Z" fill="url(#radarSweep)" />
            <line
              x1="90"
              y1="90"
              x2="90"
              y2="8"
              stroke={failed ? "#f87171" : "#22d3ee"}
              strokeWidth="1.5"
              strokeOpacity="0.85"
            />
          </g>

          {/* 4 orbital agent nodes */}
          {(
            [
              { role: "explorer", cx: 90, cy: 8, color: "#38bdf8" },
              { role: "a11y", cx: 172, cy: 90, color: "#a78bfa" },
              { role: "security", cx: 90, cy: 172, color: "#34d399" },
              { role: "fixer", cx: 8, cy: 90, color: "#fbbf24" },
            ] as const
          ).map((node) => {
            const on = activeAgents[node.role];
            return (
              <g key={node.role}>
                {on && (
                  <circle
                    cx={node.cx}
                    cy={node.cy}
                    r="9"
                    fill={node.color}
                    fillOpacity="0.25"
                    className={running ? "animate-ping" : ""}
                  />
                )}
                <circle
                  cx={node.cx}
                  cy={node.cy}
                  r={on ? 4.5 : 3}
                  fill={on ? node.color : "#3f3f46"}
                  className="transition-all duration-300"
                />
              </g>
            );
          })}
        </svg>

        {/* Centerpiece AuditLens Logo */}
        <div
          className={`absolute h-24 w-24 rounded-full p-1 transition-transform duration-500 group-hover:scale-105 ${
            running ? "animate-spin-slow" : "animate-hud-breathe"
          }`}
          style={{ animationDuration: running ? "12s" : undefined }}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src="/logo.png"
            alt="AuditLens Logo"
            className="h-full w-full object-contain drop-shadow-[0_0_16px_rgba(34,211,238,0.45)]"
          />
        </div>
      </div>

      {/* Live HUD Status Pill */}
      <div className="mt-1 inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-zinc-950/90 border border-zinc-800 text-[10px] font-mono uppercase tracking-wider text-zinc-300">
        <span
          className={`h-1.5 w-1.5 rounded-full ${
            failed
              ? "bg-red-400"
              : done
                ? "bg-emerald-400"
                : running
                  ? "bg-cyan-400 animate-ping"
                  : "bg-violet-400"
          }`}
        />
        <span>
          {failed
            ? "Halted"
            : done
              ? "Verified 100%"
              : running
                ? `Scanning ${activeCount}/4`
                : "4 Agents Ready"}
        </span>
      </div>
    </div>
  );
}

export default function AuditLensDashboard() {
  const [url, setUrl] = useState("https://example.com");
  const [llmProvider, setLlmProvider] = useState<"gemini" | "openai">("gemini");
  const [customApiKey, setCustomApiKey] = useState("");
  const [showKeyInput, setShowKeyInput] = useState(true);
  const [revealKey, setRevealKey] = useState(false);
  const [running, setRunning] = useState(false);
  const [done, setDone] = useState(false);
  const [failed, setFailed] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [activeAgents, setActiveAgents] = useState<Record<AgentRole, boolean>>({
    explorer: false,
    a11y: false,
    security: false,
    fixer: false,
  });
  const [logs, setLogs] = useState<
    Array<{ agent: AgentRole; message: string; time: string }>
  >([]);
  const [issues, setIssues] = useState<AuditIssue[]>([]);
  const [selectedIssue, setSelectedIssue] = useState<AuditIssue | null>(null);
  const [categoryFilter, setCategoryFilter] = useState<"all" | IssueCategory>(
    "all"
  );
  const [securityScore, setSecurityScore] = useState<number | null>(null);
  const [a11yScore, setA11yScore] = useState<number | null>(null);
  const [screenshotUrl, setScreenshotUrl] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const eventSourceRef = useRef<EventSource | null>(null);
  const urlInputRef = useRef<HTMLInputElement | null>(null);
  const logsEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (logs.length > 0) {
      logsEndRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [logs.length]);

  const resetState = () => {
    eventSourceRef.current?.close();
    setLogs([]);
    setIssues([]);
    setSelectedIssue(null);
    setSecurityScore(null);
    setA11yScore(null);
    setScreenshotUrl(null);
    setDone(false);
    setFailed(false);
    setError(null);
    setActiveAgents({
      explorer: false,
      a11y: false,
      security: false,
      fixer: false,
    });
  };

  const startAudit = async (target?: string) => {
    const auditUrl = (target ?? url).trim();
    if (!auditUrl) return;
    if (target) setUrl(target);

    resetState();
    setRunning(true);

    try {
      const payload: {
        url: string;
        gemini_api_key?: string;
        openai_api_key?: string;
      } = {
        url: auditUrl,
      };
      const trimmedKey = customApiKey.trim();
      if (trimmedKey) {
        if (llmProvider === "gemini") {
          payload.gemini_api_key = trimmedKey;
        } else {
          payload.openai_api_key = trimmedKey;
        }
      }

      const res = await fetch(`${API_BASE}/api/audit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (!res.ok) {
        let message = `Failed to start audit (${res.status})`;
        try {
          const errBody = (await res.json()) as {
            detail?: string | Array<{ msg?: string }>;
            error?: string;
          };
          if (typeof errBody.detail === "string") {
            message = errBody.detail;
          } else if (Array.isArray(errBody.detail) && errBody.detail[0]?.msg) {
            message = errBody.detail[0].msg.replace(/^Value error,\s*/i, "");
          } else if (errBody.error) {
            message = errBody.error;
          }
        } catch {
          // Keep default HTTP status error
        }
        throw new Error(message);
      }

      const data = (await res.json()) as {
        job_id: string;
        stream_url?: string;
      };

      const streamUrl =
        data.stream_url ||
        `${API_BASE}/api/audit/${data.job_id}/stream?url=${encodeURIComponent(
          auditUrl
        )}`;

      const es = new EventSource(streamUrl);
      eventSourceRef.current = es;

      es.onmessage = (evt) => {
        try {
          const event = JSON.parse(evt.data) as AuditEvent;
          if (event.type === "status") {
            setActiveAgents((prev) => ({ ...prev, [event.agent]: true }));
            setLogs((prev) => [
              ...prev,
              {
                agent: event.agent,
                message: event.message,
                time: new Date().toLocaleTimeString([], {
                  hour: "2-digit",
                  minute: "2-digit",
                  second: "2-digit",
                }),
              },
            ]);
          } else if (event.type === "issue") {
            setIssues((prev) => {
              const next = [...prev, event.data];
              return next;
            });
            setSelectedIssue((prev) => prev ?? event.data);
          } else if (event.type === "done") {
            if (event.status === "failed" || event.error) {
              setSecurityScore(null);
              setA11yScore(null);
              setScreenshotUrl(null);
              setFailed(true);
              setDone(false);
              setError(
                event.error ||
                  "The audit could not be completed. Verify the target URL and try again."
              );
            } else {
              setSecurityScore(event.security_score);
              setA11yScore(event.a11y_score);
              setScreenshotUrl(event.screenshot_url || null);
              setDone(true);
              setFailed(false);
            }
            setRunning(false);
            es.close();
          }
        } catch {
          // Ignore malformed chunk
        }
      };

      es.onerror = () => {
        setError("Connection to audit stream interrupted. Please try again.");
        setFailed(true);
        setRunning(false);
        es.close();
      };
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not connect to audit server"
      );
      setFailed(true);
      setRunning(false);
    }
  };

  const handleCopy = async (issue: AuditIssue) => {
    await navigator.clipboard.writeText(issue.after_code);
    setCopiedId(issue.id);
    setTimeout(() => setCopiedId(null), 1600);
  };

  const handleExportReport = () => {
    const lines: string[] = [
      `# AuditLens Report — ${url}`,
      "",
      `- **Date:** ${new Date().toLocaleString()}`,
      `- **Security Score:** ${securityScore ?? "N/A"}/100`,
      `- **Accessibility Score:** ${a11yScore ?? "N/A"}/100`,
      `- **Total Findings:** ${issues.length}`,
      "",
      "---",
      "",
    ];

    issues.forEach((issue, idx) => {
      lines.push(
        `## ${idx + 1}. [${issue.severity.toUpperCase()}] ${issue.title}`,
        `- **Category:** ${issue.category}`,
        `- **Target:** \`${issue.element}\``,
        "",
        issue.description,
        "",
        "**Before:**",
        "```",
        issue.before_code,
        "```",
        "",
        "**After (Recommended Fix):**",
        "```",
        issue.after_code,
        "```",
        "",
        "---",
        ""
      );
    });

    const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
    const href = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = href;
    a.download = `auditlens-report-${Date.now()}.md`;
    a.click();
    URL.revokeObjectURL(href);
  };

  const trimmedKey = customApiKey.trim();
  const hasCustomKey = trimmedKey.length > 0;
  const looksLikeOpenAI = trimmedKey.startsWith("sk-");
  const looksLikeGemini = trimmedKey.startsWith("AIza");
  const keyFormatHint = !hasCustomKey
    ? null
    : llmProvider === "gemini" && looksLikeOpenAI
      ? {
          tone: "amber" as const,
          text: "This looks like an OpenAI key.",
          switchTo: "openai" as const,
        }
      : llmProvider === "openai" && looksLikeGemini
        ? {
            tone: "amber" as const,
            text: "This looks like a Gemini key.",
            switchTo: "gemini" as const,
          }
        : trimmedKey.length < 16
          ? {
              tone: "amber" as const,
              text: "Key looks unusually short — double-check before running.",
              switchTo: null,
            }
          : {
              tone: "emerald" as const,
              text: `${llmProvider === "gemini" ? "Gemini" : "OpenAI"} key ready for next audit`,
              switchTo: null,
            };

  const filteredIssues =
    categoryFilter === "all"
      ? issues
      : issues.filter((i) => i.category === categoryFilter);

  const activeStageCount = Object.values(activeAgents).filter(Boolean).length;
  const pipelineProgress = failed
    ? Math.max(15, activeStageCount * 25)
    : done
      ? 100
      : running
        ? Math.max(12, activeStageCount * 24)
        : 0;

  return (
    <div className="relative min-h-screen bg-[#09090b] text-zinc-100 overflow-x-clip">
      {/* Ambient Cyber-Grid & Floating Dual-Tone Logo Auras */}
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-0 bg-cyber-grid opacity-75"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none fixed -top-40 left-1/5 h-[420px] w-[420px] rounded-full bg-cyan-500/12 blur-[130px] animate-float-slow"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none fixed top-1/3 -right-24 h-96 w-96 rounded-full bg-violet-500/12 blur-[130px] animate-float-slow"
        style={{ animationDelay: "-4s" }}
      />
      <div
        aria-hidden="true"
        className="pointer-events-none fixed bottom-0 left-1/3 h-72 w-72 rounded-full bg-emerald-500/8 blur-[120px] animate-float-slow"
        style={{ animationDelay: "-7s" }}
      />

      {/* Top Bar */}
      <header className="border-b border-zinc-800/80 bg-zinc-950/75 backdrop-blur-xl sticky top-0 z-20">
        <div className="max-w-7xl mx-auto px-5 h-16 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="relative h-9 w-9 rounded-xl bg-zinc-900/90 border border-cyan-500/30 p-0.5 flex items-center justify-center shadow-[0_0_22px_rgba(34,211,238,0.28)]">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src="/logo.png"
                alt="AuditLens"
                className={`h-full w-full object-contain ${
                  running ? "animate-spin-slow" : ""
                }`}
                style={{ animationDuration: running ? "8s" : undefined }}
              />
            </div>
            <div className="flex items-center gap-2">
              <span className="font-semibold tracking-tight text-lg bg-gradient-to-r from-cyan-300 via-white to-violet-300 bg-clip-text text-transparent">
                AuditLens
              </span>
              <span className="hidden sm:inline-block text-[11px] px-2 py-0.5 rounded-full bg-zinc-900/90 border border-zinc-800 text-zinc-400">
                Multi-Agent Auditor
              </span>
            </div>
          </div>
          <div className="flex items-center gap-2 text-xs px-2.5 py-1 rounded-full bg-zinc-900/70 border border-zinc-800/80">
            <span className="relative flex h-2 w-2">
              <span
                className={`animate-ping absolute inline-flex h-full w-full rounded-full opacity-75 ${
                  API_BASE ? "bg-emerald-400" : "bg-amber-400"
                }`}
              />
              <span
                className={`relative inline-flex rounded-full h-2 w-2 ${
                  API_BASE ? "bg-emerald-400" : "bg-amber-400"
                }`}
              />
            </span>
            <span className="text-zinc-300">
              {API_BASE ? "Live Backend Connected" : "Mock SSE Mode"}
            </span>
          </div>
        </div>
      </header>

      <main className="relative z-10 max-w-7xl mx-auto px-5 py-8 space-y-6">
        {/* Hero + URL Input */}
        <section className="relative overflow-hidden rounded-2xl border border-zinc-800/90 bg-zinc-900/45 backdrop-blur-md p-6 shadow-[0_0_60px_-20px_rgba(16,185,129,0.18)]">
          {running && (
            <div className="pointer-events-none absolute top-0 left-0 right-0 h-[2px] overflow-hidden bg-zinc-800">
              <div className="h-full w-1/2 bg-gradient-to-r from-transparent via-emerald-400 to-sky-400 animate-data-flow" />
            </div>
          )}

          <div className="flex items-center justify-between gap-6">
            <div className="flex-1 min-w-0">
              <div className="inline-flex items-center gap-1.5 text-[11px] font-medium px-2.5 py-1 rounded-full bg-emerald-500/10 border border-emerald-500/20 text-emerald-300 mb-3">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" />
                Autonomous Playwright · axe-core · Vision &amp; Security Pipeline
              </div>
              <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight bg-gradient-to-r from-white via-zinc-100 to-zinc-400 bg-clip-text text-transparent">
                Audit any live URL with autonomous agents
              </h1>
              <p className="text-sm text-zinc-400 mt-1.5 max-w-2xl">
                Paste a deployed web app URL. Four specialized agents crawl the DOM,
                inspect WCAG accessibility &amp; security headers, and generate
                ready-to-apply code fixes.
              </p>
            </div>

            <LensRadarGraphic
              running={running}
              done={done}
              failed={failed}
              activeAgents={activeAgents}
            />
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              startAudit();
            }}
            className="mt-5 flex flex-col sm:flex-row gap-3"
          >
            <div className="relative flex-1 group">
              <Globe className="w-4 h-4 text-zinc-500 group-focus-within:text-emerald-400 absolute left-3.5 top-1/2 -translate-y-1/2 transition-colors" />
              <input
                ref={urlInputRef}
                type="text"
                inputMode="url"
                required
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://your-app.com"
                className="w-full h-11 pl-10 pr-4 rounded-xl bg-zinc-950/90 border border-zinc-800 text-sm focus:outline-none focus:border-emerald-500/60 focus:ring-2 focus:ring-emerald-500/15 transition"
              />
            </div>
            <button
              type="submit"
              disabled={running}
              className="relative overflow-hidden h-11 px-6 rounded-xl bg-gradient-to-r from-emerald-500 to-emerald-400 hover:from-emerald-400 hover:to-teal-300 disabled:opacity-60 text-zinc-950 font-semibold text-sm flex items-center justify-center gap-2 shadow-[0_0_25px_-5px_rgba(16,185,129,0.5)] hover:shadow-[0_0_32px_-4px_rgba(16,185,129,0.7)] active:scale-[0.99] transition-all cursor-pointer"
            >
              {!running && (
                <span className="pointer-events-none absolute inset-0 w-1/2 bg-gradient-to-r from-transparent via-white/30 to-transparent animate-shimmer" />
              )}
              {running ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  Auditing...
                </>
              ) : (
                <>
                  Run Audit
                  <ArrowRight className="w-4 h-4" />
                </>
              )}
            </button>
          </form>

          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-zinc-500">
            <div className="flex flex-wrap items-center gap-2">
              <span>Try:</span>
              {EXAMPLE_URLS.map((example) => (
                <button
                  key={example}
                  type="button"
                  disabled={running}
                  onClick={() => startAudit(example)}
                  className="px-2.5 py-1 rounded-lg bg-zinc-950 border border-zinc-800 hover:border-zinc-700 text-zinc-300 transition cursor-pointer"
                >
                  {example.replace("https://", "")}
                </button>
              ))}
            </div>
            <button
              type="button"
              aria-expanded={showKeyInput}
              onClick={() => setShowKeyInput((v) => !v)}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border transition cursor-pointer ${
                hasCustomKey
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/15"
                  : "border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-zinc-200 hover:border-zinc-700"
              }`}
            >
              <KeyRound className="w-3.5 h-3.5" />
              {hasCustomKey
                ? `BYOK Active (${llmProvider === "gemini" ? "Gemini" : "OpenAI"})`
                : "API Key (Gemini / OpenAI)"}
              {showKeyInput ? (
                <ChevronUp className="w-3.5 h-3.5 opacity-70" />
              ) : (
                <ChevronDown className="w-3.5 h-3.5 opacity-70" />
              )}
            </button>
          </div>

          {showKeyInput && (
            <div className="mt-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5 space-y-2.5">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div>
                  <div className="text-xs font-medium text-zinc-200">
                    Bring Your Own AI Key
                  </div>
                  <p className="text-[11px] text-zinc-500">
                    Enables Vision UI screenshot checks and AI-tailored code patches.
                  </p>
                </div>
                <div className="inline-flex rounded-lg border border-zinc-800 bg-zinc-900/80 p-0.5 self-start sm:self-auto">
                  {(["gemini", "openai"] as const).map((provider) => (
                    <button
                      key={provider}
                      type="button"
                      disabled={running}
                      onClick={() => setLlmProvider(provider)}
                      className={`px-2.5 py-1 rounded-md text-[11px] font-medium transition cursor-pointer disabled:opacity-60 ${
                        llmProvider === provider
                          ? "bg-zinc-800 text-zinc-100 shadow-sm"
                          : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      {provider === "gemini" ? "Gemini" : "OpenAI"}
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex items-center gap-2">
                <div className="relative flex-1">
                  <input
                    type={revealKey ? "text" : "password"}
                    autoComplete="off"
                    spellCheck={false}
                    disabled={running}
                    value={customApiKey}
                    onChange={(e) => setCustomApiKey(e.target.value)}
                    placeholder={
                      llmProvider === "gemini"
                        ? "AIza... (optional Gemini API key)"
                        : "sk-... (optional OpenAI API key)"
                    }
                    className="w-full h-9 pl-3 pr-9 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-200 placeholder:font-sans placeholder:text-zinc-600 focus:outline-none focus:border-emerald-500/60 disabled:opacity-60 transition"
                  />
                  <button
                    type="button"
                    onClick={() => setRevealKey((v) => !v)}
                    aria-label={revealKey ? "Hide API key" : "Show API key"}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 text-zinc-500 hover:text-zinc-300 transition cursor-pointer"
                  >
                    {revealKey ? (
                      <EyeOff className="w-3.5 h-3.5" />
                    ) : (
                      <Eye className="w-3.5 h-3.5" />
                    )}
                  </button>
                </div>
                {customApiKey && (
                  <button
                    type="button"
                    disabled={running}
                    onClick={() => {
                      setCustomApiKey("");
                      setRevealKey(false);
                    }}
                    className="h-9 px-3 rounded-lg bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-xs text-zinc-400 hover:text-zinc-200 disabled:opacity-60 transition cursor-pointer"
                  >
                    Clear
                  </button>
                )}
              </div>

              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-[11px]">
                <div className="flex items-center gap-1.5 text-zinc-500">
                  <ShieldCheck className="w-3.5 h-3.5 text-emerald-500/80 shrink-0" />
                  <span>
                    Kept only in tab memory and sent per audit — never saved to any database.
                  </span>
                </div>
                {keyFormatHint && (
                  <div
                    className={`flex items-center gap-2 shrink-0 ${
                      keyFormatHint.tone === "emerald"
                        ? "text-emerald-400"
                        : "text-amber-400"
                    }`}
                  >
                    <span>{keyFormatHint.text}</span>
                    {keyFormatHint.switchTo && (
                      <button
                        type="button"
                        disabled={running}
                        onClick={() => setLlmProvider(keyFormatHint.switchTo!)}
                        className="underline hover:text-amber-300 cursor-pointer"
                      >
                        Switch to {keyFormatHint.switchTo === "openai" ? "OpenAI" : "Gemini"}
                      </button>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}

          {error && (
            <div
              role="alert"
              className="mt-4 rounded-xl border border-red-500/30 bg-red-500/10 p-4 space-y-3"
            >
              <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
                <div className="flex items-start gap-2.5 text-red-300">
                  <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0 text-red-400" />
                  <div className="space-y-1">
                    <div className="text-sm font-semibold text-red-200">
                      {failed ? "Audit Failed" : "Could Not Start Audit"}
                    </div>
                    <p className="text-xs text-red-300/90 leading-relaxed">
                      {error}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => {
                      resetState();
                      urlInputRef.current?.focus();
                    }}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-zinc-900 hover:bg-zinc-800 border border-zinc-700 text-xs text-zinc-200 transition cursor-pointer"
                  >
                    Edit URL
                  </button>
                  <button
                    type="button"
                    onClick={() => startAudit()}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-red-500/20 hover:bg-red-500/30 border border-red-500/30 text-xs font-medium text-red-200 transition cursor-pointer"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    Retry Audit
                  </button>
                </div>
              </div>
            </div>
          )}
        </section>

        {/* Pipeline Progress Track (when running/done/failed) */}
        {(running || done || failed) && (
          <div className="animate-slide-up-fade space-y-1.5">
            <div className="flex items-center justify-between text-[11px] font-mono text-zinc-400">
              <span>
                {failed
                  ? "Pipeline halted"
                  : done
                    ? "Pipeline complete — all 4 stages verified"
                    : "Autonomous audit pipeline executing..."}
              </span>
              <span className="text-zinc-300">{pipelineProgress}%</span>
            </div>
            <div className="relative h-1.5 w-full rounded-full bg-zinc-900 border border-zinc-800/80 overflow-hidden">
              <div
                className={`h-full rounded-full transition-all duration-500 ease-out ${
                  failed
                    ? "bg-gradient-to-r from-red-500 to-orange-400"
                    : "bg-gradient-to-r from-cyan-400 via-violet-400 to-emerald-400"
                }`}
                style={{ width: `${pipelineProgress}%` }}
              />
              {running && (
                <div className="pointer-events-none absolute top-0 bottom-0 w-24 bg-gradient-to-r from-transparent via-white/50 to-transparent animate-packet-travel" />
              )}
            </div>
          </div>
        )}

        {/* Agent Pipeline Strip + Scores */}
        <section className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-8 grid grid-cols-2 sm:grid-cols-4 gap-3">
            {(Object.keys(AGENT_META) as AgentRole[]).map((role, idx) => {
              const meta = AGENT_META[role];
              const Icon = meta.icon;
              const isActive = activeAgents[role];
              const isFailedRole = failed && isActive;
              return (
                <div
                  key={role}
                  className={`relative overflow-hidden rounded-xl border p-3.5 transition-all duration-300 hover:-translate-y-0.5 ${
                    isFailedRole
                      ? "border-red-500/40 bg-red-500/10 text-red-400 shadow-[0_0_24px_-10px_rgba(248,113,113,0.45)]"
                      : isActive
                        ? `${meta.color} shadow-[0_0_24px_-12px_currentColor]`
                        : "border-zinc-800/90 bg-zinc-900/40 text-zinc-500"
                  }`}
                >
                  {isActive && running && (
                    <div className="pointer-events-none absolute inset-0 overflow-hidden">
                      <div className="h-full w-1/2 bg-gradient-to-r from-transparent via-white/[0.08] to-transparent animate-shimmer" />
                    </div>
                  )}

                  <div className="relative flex items-center justify-between">
                    <div className="flex items-center gap-1.5">
                      <Icon
                        className={`w-4 h-4 ${
                          isActive && running && role === "explorer"
                            ? "animate-spin-slow"
                            : ""
                        }`}
                      />
                      <span className="text-[10px] font-mono opacity-60">
                        0{idx + 1}
                      </span>
                    </div>
                    {isActive && running && (
                      <span className="relative flex h-2 w-2">
                        <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-current opacity-75" />
                        <span className="relative inline-flex rounded-full h-2 w-2 bg-current" />
                      </span>
                    )}
                    {isActive && done && !failed && (
                      <span className="animate-scale-pop inline-flex h-5 w-5 items-center justify-center rounded-full bg-current/15">
                        <Check className="w-3 h-3" />
                      </span>
                    )}
                    {isFailedRole && <XCircle className="w-4 h-4 text-red-400" />}
                  </div>

                  <div className="relative mt-2.5 font-medium text-sm text-zinc-100">
                    {meta.label}
                  </div>
                  <div className="relative text-[11px] opacity-80">
                    {isFailedRole ? "Stopped on error" : meta.desc}
                  </div>

                  {/* Animated bottom progress accent */}
                  <div className="mt-3 h-0.5 w-full rounded-full bg-zinc-800/80 overflow-hidden">
                    {isActive && running && (
                      <div className="h-full w-1/2 bg-current animate-data-flow" />
                    )}
                    {isActive && done && !failed && (
                      <div className="h-full w-full bg-current transition-all duration-500" />
                    )}
                    {isFailedRole && <div className="h-full w-full bg-red-400" />}
                  </div>
                </div>
              );
            })}
          </div>

          <div className="lg:col-span-4 grid grid-cols-2 gap-3">
            <ScoreGauge
              label="Security"
              icon={ShieldCheck}
              iconColor="text-emerald-400"
              score={securityScore}
              running={running}
              failed={failed}
            />
            <ScoreGauge
              label="Accessibility"
              icon={Eye}
              iconColor="text-violet-400"
              score={a11yScore}
              running={running}
              failed={failed}
            />
          </div>
        </section>

        {/* Live Browser Crawl Motion Visualizer (shown while scanning before screenshot arrives) */}
        {running && !screenshotUrl && (
          <section className="animate-scale-pop rounded-2xl border border-cyan-500/25 bg-zinc-900/50 backdrop-blur-md overflow-hidden shadow-[0_0_50px_-20px_rgba(34,211,238,0.35)]">
            <div className="flex items-center justify-between px-4 py-2.5 border-b border-zinc-800/80 bg-zinc-950/80">
              <div className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 rounded-full bg-red-500/70" />
                <span className="h-2.5 w-2.5 rounded-full bg-amber-500/70" />
                <span className="h-2.5 w-2.5 rounded-full bg-emerald-500/70" />
                <span className="ml-2 text-[11px] font-mono text-zinc-400 truncate max-w-md">
                  {url}
                </span>
              </div>
              <span className="text-[10px] font-mono uppercase tracking-wider text-cyan-300 animate-pulse">
                Live Viewport Capture
              </span>
            </div>
            <div className="relative h-56 flex flex-col items-center justify-center bg-cyber-grid overflow-hidden px-4">
              <div
                aria-hidden="true"
                className="pointer-events-none absolute inset-x-0 top-0 h-20 bg-gradient-to-b from-transparent via-cyan-400/20 to-violet-400/45 border-b border-cyan-300/70 animate-scan-sweep"
                style={{ animationIterationCount: "infinite", animationDuration: "2.2s" }}
              />
              <div className="relative h-16 w-16 animate-hud-breathe">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src="/logo.png"
                  alt="AuditLens Scanning"
                  className="h-full w-full object-contain"
                />
              </div>
              <p className="mt-3 text-xs font-mono text-zinc-300">
                Capturing DOM, headers, cookies &amp; accessibility tree...
              </p>
            </div>
          </section>
        )}

        {/* Idle Feature Showcase (before first run) */}
        {logs.length === 0 && !running && !error && (
          <section className="grid grid-cols-1 md:grid-cols-3 gap-3 animate-slide-up-fade">
            {[
              {
                icon: Globe,
                accent: "text-sky-400 border-sky-500/20 bg-sky-500/10",
                title: "Deep Browser Telemetry",
                body: "Headless Chromium crawls same-origin routes, response headers, cookies, and JS bundles.",
              },
              {
                icon: Eye,
                accent: "text-violet-400 border-violet-500/20 bg-violet-500/10",
                title: "WCAG 2.1 + Vision AI",
                body: "Combines axe-core rules, DOM heuristics, and optional Vision LLM screenshot inspection.",
              },
              {
                icon: Wrench,
                accent: "text-emerald-400 border-emerald-500/20 bg-emerald-500/10",
                title: "Instant Ranked Diffs",
                body: "Deduplicated Critical-to-Low findings with copy-ready Before → After patches and Markdown export.",
              },
            ].map((item, i) => {
              const CardIcon = item.icon;
              return (
                <div
                  key={item.title}
                  style={{ animationDelay: `${i * 75}ms` }}
                  className="animate-slide-up-fade rounded-xl border border-zinc-800/80 bg-zinc-900/35 p-4 hover:border-zinc-700/80 hover:-translate-y-0.5 transition-all"
                >
                  <div
                    className={`inline-flex h-8 w-8 items-center justify-center rounded-lg border ${item.accent}`}
                  >
                    <CardIcon className="w-4 h-4" />
                  </div>
                  <h2 className="mt-3 text-sm font-medium text-zinc-100">
                    {item.title}
                  </h2>
                  <p className="mt-1 text-xs text-zinc-400 leading-relaxed">
                    {item.body}
                  </p>
                </div>
              );
            })}
          </section>
        )}

        {/* Live Agent Log */}
        {logs.length > 0 && (
          <section className="animate-slide-up-fade rounded-2xl border border-zinc-800/90 bg-zinc-950/90 backdrop-blur-sm p-4">
            <div className="flex items-center justify-between gap-2 mb-3">
              <div className="flex items-center gap-2 text-xs font-medium text-zinc-400">
                <Terminal className="w-3.5 h-3.5 text-emerald-400" />
                <span>Live Agent Feed</span>
                {running && (
                  <span className="inline-block h-3.5 w-1.5 bg-emerald-400 animate-pulse rounded-[1px]" />
                )}
              </div>
              {done && issues.length > 0 && (
                <button
                  type="button"
                  onClick={handleExportReport}
                  className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-zinc-900 hover:bg-zinc-800 border border-zinc-700 text-zinc-200 transition cursor-pointer"
                >
                  <Download className="w-3.5 h-3.5" />
                  Export Report (.md)
                </button>
              )}
            </div>
            <div className="space-y-1.5 max-h-44 overflow-y-auto font-mono text-xs pr-1">
              {logs.map((log, i) => (
                <div
                  key={i}
                  className="animate-slide-up-fade flex items-start gap-2.5"
                >
                  <span className="text-zinc-600 shrink-0">{log.time}</span>
                  <span className="uppercase text-[10px] px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-300 shrink-0 w-20 text-center">
                    {log.agent}
                  </span>
                  <span className="text-zinc-300">{log.message}</span>
                </div>
              ))}
              <div ref={logsEndRef} />
            </div>
          </section>
        )}

        {/* Screenshot Preview with Laser Scanner Sweep */}
        {screenshotUrl && (
          <section className="animate-scale-pop rounded-2xl border border-zinc-800/90 bg-zinc-900/45 p-4 space-y-3">
            <div className="flex items-center justify-between gap-2 text-xs font-medium text-zinc-400">
              <div className="flex items-center gap-2">
                <Camera className="w-3.5 h-3.5 text-sky-400" />
                Captured Page Screenshot
              </div>
              <span className="text-[11px] font-mono text-zinc-500 truncate max-w-xs">
                {url}
              </span>
            </div>
            <div className="rounded-xl overflow-hidden border border-zinc-800 bg-zinc-950 shadow-2xl">
              <div className="flex items-center gap-1.5 px-3 py-2 border-b border-zinc-800/80 bg-zinc-900/80">
                <span className="h-2.5 w-2.5 rounded-full bg-red-500/70" />
                <span className="h-2.5 w-2.5 rounded-full bg-amber-500/70" />
                <span className="h-2.5 w-2.5 rounded-full bg-emerald-500/70" />
                <span className="ml-2 text-[10px] font-mono text-zinc-500 truncate">
                  {url}
                </span>
              </div>
              <div className="relative overflow-hidden">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={screenshotUrl}
                  alt={`Screenshot of ${url}`}
                  className="w-full max-h-[420px] object-cover object-top"
                />
                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-x-0 top-0 h-16 bg-gradient-to-b from-transparent via-emerald-400/25 to-emerald-400/60 border-b border-emerald-300/80 animate-scan-sweep"
                />
              </div>
            </div>
          </section>
        )}

        {/* Issues + Before/After Diff Viewer */}
        {issues.length > 0 && (
          <section className="animate-slide-up-fade grid grid-cols-1 lg:grid-cols-12 gap-5">
            {/* Issue List */}
            <div className="lg:col-span-5 space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="font-semibold text-sm">
                  Findings ({filteredIssues.length})
                </h2>
                <div className="flex gap-1 text-xs">
                  {(["all", "security", "accessibility"] as const).map(
                    (cat) => (
                      <button
                        key={cat}
                        type="button"
                        onClick={() => setCategoryFilter(cat)}
                        className={`px-2.5 py-1 rounded-lg capitalize transition cursor-pointer ${
                          categoryFilter === cat
                            ? "bg-zinc-800 text-zinc-100"
                            : "text-zinc-500 hover:text-zinc-300"
                        }`}
                      >
                        {cat}
                      </button>
                    )
                  )}
                </div>
              </div>

              <div className="space-y-2">
                {filteredIssues.map((issue, idx) => {
                  const isSelected = selectedIssue?.id === issue.id;
                  return (
                    <button
                      key={issue.id}
                      type="button"
                      style={{ animationDelay: `${Math.min(idx, 10) * 45}ms` }}
                      onClick={() => setSelectedIssue(issue)}
                      className={`animate-slide-up-fade w-full text-left rounded-xl border p-3.5 transition-all duration-200 cursor-pointer hover:-translate-y-0.5 ${
                        isSelected
                          ? "border-emerald-500/50 bg-emerald-500/10 shadow-[0_0_24px_-12px_rgba(16,185,129,0.5)]"
                          : "border-zinc-800/90 bg-zinc-900/35 hover:border-zinc-700"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className={`text-[10px] uppercase font-medium px-2 py-0.5 rounded-full border inline-flex items-center gap-1 ${
                            SEVERITY_BADGE[issue.severity]
                          }`}
                        >
                          {issue.severity === "critical" && (
                            <span className="h-1.5 w-1.5 rounded-full bg-red-400 animate-pulse" />
                          )}
                          {issue.severity}
                        </span>
                        <span className="text-[11px] capitalize text-zinc-500">
                          {issue.category}
                        </span>
                      </div>
                      <div className="mt-2 text-sm font-medium text-zinc-100">
                        {issue.title}
                      </div>
                      <div className="mt-1 text-xs text-zinc-400 line-clamp-2">
                        {issue.description}
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Diff Viewer */}
            <div className="lg:col-span-7">
              {selectedIssue ? (
                <div
                  key={selectedIssue.id}
                  className="animate-scale-pop rounded-2xl border border-zinc-800/90 bg-zinc-900/50 backdrop-blur-sm p-5 sticky top-24 space-y-4"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <span
                          className={`text-[10px] uppercase font-medium px-2 py-0.5 rounded-full border ${
                            SEVERITY_BADGE[selectedIssue.severity]
                          }`}
                        >
                          {selectedIssue.severity}
                        </span>
                        <span className="text-xs capitalize text-zinc-400">
                          {selectedIssue.category}
                        </span>
                      </div>
                      <h3 className="text-lg font-semibold mt-2">
                        {selectedIssue.title}
                      </h3>
                      <p className="text-sm text-zinc-400 mt-1">
                        {selectedIssue.description}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleCopy(selectedIssue)}
                      className="shrink-0 h-9 px-3.5 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-xs font-medium flex items-center gap-1.5 transition cursor-pointer"
                    >
                      {copiedId === selectedIssue.id ? (
                        <>
                          <Check className="w-3.5 h-3.5 text-emerald-400" />
                          Copied
                        </>
                      ) : (
                        <>
                          <Copy className="w-3.5 h-3.5" />
                          Copy Fix
                        </>
                      )}
                    </button>
                  </div>

                  <div className="text-xs font-mono bg-zinc-950 border border-zinc-800 rounded-lg px-3 py-2 text-zinc-400 truncate">
                    Target: {selectedIssue.element}
                  </div>

                  <div className="grid grid-cols-1 gap-3">
                    <div className="rounded-xl border border-red-500/20 bg-red-500/5 overflow-hidden">
                      <div className="px-3 py-1.5 text-[11px] font-medium text-red-400 border-b border-red-500/20 bg-red-500/5">
                        Before (Current)
                      </div>
                      <pre className="p-3.5 text-xs font-mono text-red-200/90 overflow-x-auto leading-relaxed">
                        {selectedIssue.before_code}
                      </pre>
                    </div>

                    <div className="rounded-xl border border-emerald-500/25 bg-emerald-500/5 overflow-hidden">
                      <div className="px-3 py-1.5 text-[11px] font-medium text-emerald-400 border-b border-emerald-500/20 bg-emerald-500/5">
                        After (Recommended Fix)
                      </div>
                      <pre className="p-3.5 text-xs font-mono text-emerald-200/90 overflow-x-auto leading-relaxed">
                        {selectedIssue.after_code}
                      </pre>
                    </div>
                  </div>
                </div>
              ) : (
                <div className="rounded-2xl border border-dashed border-zinc-800 p-10 text-center text-sm text-zinc-500">
                  Select an issue to inspect the recommended code fix.
                </div>
              )}
            </div>
          </section>
        )}
      </main>

      <footer className="relative z-10 border-t border-zinc-800/70 bg-zinc-950/60 backdrop-blur-md mt-12">
        <div className="max-w-7xl mx-auto px-5 py-5 flex flex-col sm:flex-row items-center justify-between gap-3 text-xs text-zinc-500">
          <div className="flex items-center gap-2.5">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/logo.png" alt="AuditLens" className="h-6 w-6 object-contain" />
            <span className="font-medium text-zinc-300">AuditLens</span>
            <span>·</span>
            <span>Autonomous Security &amp; Accessibility Auditor</span>
          </div>
          <div className="text-[11px] text-zinc-500">
            Zero-Database BYOK · Playwright · axe-core
          </div>
        </div>
      </footer>
    </div>
  );
}
