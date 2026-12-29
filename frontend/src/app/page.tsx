"use client";

import { useState, useRef } from "react";
import {
  ShieldCheck,
  Eye,
  Globe,
  Wrench,
  Sparkles,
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

export default function AuditLensDashboard() {
  const [url, setUrl] = useState("https://example.com");
  const [geminiApiKey, setGeminiApiKey] = useState("");
  const [showKeyInput, setShowKeyInput] = useState(false);
  const [running, setRunning] = useState(false);
  const [done, setDone] = useState(false);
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

  const resetState = () => {
    eventSourceRef.current?.close();
    setLogs([]);
    setIssues([]);
    setSelectedIssue(null);
    setSecurityScore(null);
    setA11yScore(null);
    setScreenshotUrl(null);
    setDone(false);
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
      const payload: { url: string; gemini_api_key?: string } = {
        url: auditUrl,
      };
      if (geminiApiKey.trim()) {
        payload.gemini_api_key = geminiApiKey.trim();
      }

      const res = await fetch(`${API_BASE}/api/audit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (!res.ok) {
        throw new Error(`Failed to start audit (${res.status})`);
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
            setSecurityScore(event.security_score);
            setA11yScore(event.a11y_score);
            setScreenshotUrl(event.screenshot_url || null);
            setDone(true);
            setRunning(false);
            es.close();
          }
        } catch {
          // Ignore malformed chunk
        }
      };

      es.onerror = () => {
        setError("Connection to audit stream interrupted. Please try again.");
        setRunning(false);
        es.close();
      };
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not connect to audit server"
      );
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

  const filteredIssues =
    categoryFilter === "all"
      ? issues
      : issues.filter((i) => i.category === categoryFilter);

  return (
    <div className="min-h-screen bg-[#09090b] text-zinc-100">
      {/* Top Bar */}
      <header className="border-b border-zinc-800/80 bg-zinc-950/80 backdrop-blur sticky top-0 z-20">
        <div className="max-w-7xl mx-auto px-5 h-16 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="h-8 w-8 rounded-lg bg-gradient-to-br from-emerald-400 to-sky-500 flex items-center justify-center text-zinc-950 font-bold">
              <Sparkles className="w-4 h-4" />
            </div>
            <span className="font-semibold tracking-tight text-lg">
              AuditLens
            </span>
            <span className="hidden sm:inline-block text-xs px-2 py-0.5 rounded-full bg-zinc-900 border border-zinc-800 text-zinc-400">
              Multi-Agent Auditor
            </span>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span
              className={`h-2 w-2 rounded-full ${
                API_BASE ? "bg-emerald-400" : "bg-amber-400"
              }`}
            />
            <span className="text-zinc-400">
              {API_BASE ? "Live Backend Connected" : "Mock SSE Mode"}
            </span>
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-5 py-8 space-y-6">
        {/* Hero + URL Input */}
        <section className="rounded-2xl border border-zinc-800 bg-zinc-900/40 p-6">
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight">
            Audit any live URL with autonomous agents
          </h1>
          <p className="text-sm text-zinc-400 mt-1.5 max-w-2xl">
            Paste a deployed web app URL. Four specialized agents crawl the DOM,
            inspect WCAG accessibility &amp; security headers, and generate
            ready-to-apply code fixes.
          </p>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              startAudit();
            }}
            className="mt-5 flex flex-col sm:flex-row gap-3"
          >
            <div className="relative flex-1">
              <Globe className="w-4 h-4 text-zinc-500 absolute left-3.5 top-1/2 -translate-y-1/2" />
              <input
                type="url"
                required
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://your-app.com"
                className="w-full h-11 pl-10 pr-4 rounded-xl bg-zinc-950 border border-zinc-800 text-sm focus:outline-none focus:border-emerald-500/60 transition"
              />
            </div>
            <button
              type="submit"
              disabled={running}
              className="h-11 px-6 rounded-xl bg-emerald-500 hover:bg-emerald-400 disabled:opacity-60 text-zinc-950 font-medium text-sm flex items-center justify-center gap-2 transition cursor-pointer"
            >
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
              onClick={() => setShowKeyInput((v) => !v)}
              className="inline-flex items-center gap-1.5 text-zinc-400 hover:text-zinc-200 transition cursor-pointer"
            >
              <KeyRound className="w-3.5 h-3.5" />
              {geminiApiKey.trim()
                ? "Custom Gemini Key Added"
                : "Use Custom Gemini API Key"}
            </button>
          </div>

          {showKeyInput && (
            <div className="mt-3 flex flex-col sm:flex-row sm:items-center gap-2">
              <input
                type="password"
                value={geminiApiKey}
                onChange={(e) => setGeminiApiKey(e.target.value)}
                placeholder="Optional: AIza... (sent only for this audit, never stored)"
                className="flex-1 h-9 px-3 rounded-lg bg-zinc-950 border border-zinc-800 text-xs focus:outline-none focus:border-emerald-500/60 transition"
              />
              {geminiApiKey && (
                <button
                  type="button"
                  onClick={() => setGeminiApiKey("")}
                  className="h-9 px-3 rounded-lg bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-xs text-zinc-400 transition cursor-pointer"
                >
                  Clear
                </button>
              )}
            </div>
          )}

          {error && (
            <div className="mt-4 flex items-center justify-between gap-3 text-xs text-red-400 bg-red-500/10 border border-red-500/20 rounded-xl px-3.5 py-2.5">
              <div className="flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0" />
                <span>{error}</span>
              </div>
              <button
                type="button"
                onClick={() => startAudit()}
                className="shrink-0 inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-red-500/15 hover:bg-red-500/25 text-red-300 transition cursor-pointer"
              >
                <RotateCcw className="w-3 h-3" />
                Retry
              </button>
            </div>
          )}
        </section>

        {/* Agent Pipeline Strip + Scores */}
        <section className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-8 grid grid-cols-2 sm:grid-cols-4 gap-3">
            {(Object.keys(AGENT_META) as AgentRole[]).map((role) => {
              const meta = AGENT_META[role];
              const Icon = meta.icon;
              const isActive = activeAgents[role];
              return (
                <div
                  key={role}
                  className={`rounded-xl border p-3.5 transition ${
                    isActive
                      ? meta.color
                      : "border-zinc-800 bg-zinc-900/30 text-zinc-500"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <Icon className="w-4 h-4" />
                    {isActive && running && (
                      <span className="h-1.5 w-1.5 rounded-full bg-current animate-pulse" />
                    )}
                    {isActive && done && <Check className="w-3.5 h-3.5" />}
                  </div>
                  <div className="mt-2.5 font-medium text-sm text-zinc-100">
                    {meta.label}
                  </div>
                  <div className="text-[11px] opacity-80">{meta.desc}</div>
                </div>
              );
            })}
          </div>

          <div className="lg:col-span-4 grid grid-cols-2 gap-3">
            <div className="rounded-xl border border-zinc-800 bg-zinc-900/40 p-3.5 flex flex-col justify-between">
              <div className="text-xs text-zinc-400 flex items-center gap-1.5">
                <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
                Security
              </div>
              <div
                className={`text-3xl font-bold tracking-tight mt-1 ${scoreColor(
                  securityScore
                )}`}
              >
                {securityScore !== null ? securityScore : "--"}
                <span className="text-xs font-normal text-zinc-500">/100</span>
              </div>
            </div>
            <div className="rounded-xl border border-zinc-800 bg-zinc-900/40 p-3.5 flex flex-col justify-between">
              <div className="text-xs text-zinc-400 flex items-center gap-1.5">
                <Eye className="w-3.5 h-3.5 text-violet-400" />
                Accessibility
              </div>
              <div
                className={`text-3xl font-bold tracking-tight mt-1 ${scoreColor(
                  a11yScore
                )}`}
              >
                {a11yScore !== null ? a11yScore : "--"}
                <span className="text-xs font-normal text-zinc-500">/100</span>
              </div>
            </div>
          </div>
        </section>

        {/* Live Agent Log */}
        {logs.length > 0 && (
          <section className="rounded-2xl border border-zinc-800 bg-zinc-950 p-4">
            <div className="flex items-center justify-between gap-2 mb-3">
              <div className="flex items-center gap-2 text-xs font-medium text-zinc-400">
                <Terminal className="w-3.5 h-3.5" />
                Live Agent Feed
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
            <div className="space-y-1.5 max-h-40 overflow-y-auto font-mono text-xs">
              {logs.map((log, i) => (
                <div key={i} className="flex items-start gap-2.5">
                  <span className="text-zinc-600 shrink-0">{log.time}</span>
                  <span className="uppercase text-[10px] px-1.5 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-300 shrink-0 w-20 text-center">
                    {log.agent}
                  </span>
                  <span className="text-zinc-300">{log.message}</span>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* Screenshot Preview (shown when backend returns screenshot_url) */}
        {screenshotUrl && (
          <section className="rounded-2xl border border-zinc-800 bg-zinc-900/40 p-4 space-y-3">
            <div className="flex items-center gap-2 text-xs font-medium text-zinc-400">
              <Camera className="w-3.5 h-3.5" />
              Captured Page Screenshot
            </div>
            <div className="rounded-xl overflow-hidden border border-zinc-800 bg-zinc-950">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={screenshotUrl}
                alt={`Screenshot of ${url}`}
                className="w-full max-h-[420px] object-cover object-top"
              />
            </div>
          </section>
        )}

        {/* Issues + Before/After Diff Viewer */}
        {issues.length > 0 && (
          <section className="grid grid-cols-1 lg:grid-cols-12 gap-5">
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
                {filteredIssues.map((issue) => {
                  const isSelected = selectedIssue?.id === issue.id;
                  return (
                    <button
                      key={issue.id}
                      type="button"
                      onClick={() => setSelectedIssue(issue)}
                      className={`w-full text-left rounded-xl border p-3.5 transition cursor-pointer ${
                        isSelected
                          ? "border-emerald-500/50 bg-emerald-500/5"
                          : "border-zinc-800 bg-zinc-900/30 hover:border-zinc-700"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className={`text-[10px] uppercase font-medium px-2 py-0.5 rounded-full border ${
                            SEVERITY_BADGE[issue.severity]
                          }`}
                        >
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
                <div className="rounded-2xl border border-zinc-800 bg-zinc-900/40 p-5 sticky top-24 space-y-4">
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
    </div>
  );
}
