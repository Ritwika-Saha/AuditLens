import type { AuditEvent } from "@/types/audit";

export function buildMockAuditEvents(url: string): AuditEvent[] {
  const host = (() => {
    try {
      return new URL(url).hostname;
    } catch {
      return url;
    }
  })();

  return [
    {
      type: "status",
      agent: "explorer",
      message: `Launching headless Chromium and navigating to ${url}...`,
    },
    {
      type: "status",
      agent: "explorer",
      message: `Captured DOM snapshot, 4 routes, response headers, and 3 JS bundles on ${host}.`,
    },
    {
      type: "status",
      agent: "a11y",
      message: "Running axe-core WCAG 2.1 AA rules and visual contrast inspection...",
    },
    {
      type: "status",
      agent: "security",
      message: "Inspecting HTTP security headers, cookie attributes, and frontend JS bundles...",
    },
    {
      type: "issue",
      data: {
        id: "sec-csp-001",
        category: "security",
        severity: "critical",
        title: "Missing Content-Security-Policy (CSP) Header",
        description:
          "No Content-Security-Policy header was returned. This leaves the app exposed to cross-site scripting (XSS) and unauthorized script injection.",
        element: `HTTP Response Header (${host})`,
        before_code: `// next.config.ts (no security headers configured)\nconst nextConfig = {\n  reactStrictMode: true,\n};`,
        after_code: `// next.config.ts\nconst nextConfig = {\n  reactStrictMode: true,\n  async headers() {\n    return [\n      {\n        source: "/(.*)",\n        headers: [\n          {\n            key: "Content-Security-Policy",\n            value: "default-src 'self'; script-src 'self'; object-src 'none';",\n          },\n        ],\n      },\n    ];\n  },\n};`,
      },
    },
    {
      type: "issue",
      data: {
        id: "a11y-img-alt-001",
        category: "accessibility",
        severity: "high",
        title: "Images missing descriptive alt text",
        description:
          "Found 2 informative hero/product images without an alt attribute, making them invisible to screen reader users.",
        element: `<img src="/hero-banner.png" class="w-full rounded-xl" />`,
        before_code: `<img\n  src="/hero-banner.png"\n  className="w-full rounded-xl"\n/>`,
        after_code: `<img\n  src="/hero-banner.png"\n  alt="Dashboard preview showing live security and accessibility audit scores"\n  className="w-full rounded-xl"\n/>`,
      },
    },
    {
      type: "issue",
      data: {
        id: "sec-cookie-002",
        category: "security",
        severity: "high",
        title: "Session cookie missing HttpOnly & SameSite flags",
        description:
          "A cookie returned by the server can be read by client-side JavaScript, increasing session hijacking risk if XSS occurs.",
        element: `Set-Cookie: session_id=eyJhbGci...; Path=/`,
        before_code: `Set-Cookie: session_id=eyJhbGci...; Path=/`,
        after_code: `Set-Cookie: session_id=eyJhbGci...; Path=/; HttpOnly; Secure; SameSite=Lax`,
      },
    },
    {
      type: "issue",
      data: {
        id: "a11y-contrast-002",
        category: "accessibility",
        severity: "medium",
        title: "Insufficient color contrast on secondary CTA button",
        description:
          "Computed contrast ratio is 2.9:1 (below the WCAG AA minimum of 4.5:1 for normal text).",
        element: `<button class="text-slate-400 bg-slate-200">Learn more</button>`,
        before_code: `<button className="bg-slate-200 text-slate-400 px-4 py-2 rounded-lg">\n  Learn more\n</button>`,
        after_code: `<button className="bg-slate-900 text-white px-4 py-2 rounded-lg">\n  Learn more\n</button>`,
      },
    },
    {
      type: "status",
      agent: "fixer",
      message: "Deduplicating findings, ranking by risk, and generating minimal code patches...",
    },
    {
      type: "issue",
      data: {
        id: "sec-xframe-003",
        category: "security",
        severity: "low",
        title: "Missing X-Frame-Options header",
        description:
          "Without X-Frame-Options (or frame-ancestors in CSP), the page could be embedded in a malicious iframe for clickjacking.",
        element: `HTTP Response Header (${host})`,
        before_code: `// Header absent from response`,
        after_code: `X-Frame-Options: DENY\nX-Content-Type-Options: nosniff\nReferrer-Policy: strict-origin-when-cross-origin`,
      },
    },
    {
      type: "status",
      agent: "fixer",
      message: "Verified 5 patch suggestions. Audit complete.",
    },
    {
      type: "done",
      security_score: 72,
      a11y_score: 84,
    },
  ];
}
