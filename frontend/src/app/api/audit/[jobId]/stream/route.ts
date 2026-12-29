import { buildMockAuditEvents } from "@/lib/mock-audit";

export async function GET(req: Request) {
  const { searchParams } = new URL(req.url);
  const targetUrl = searchParams.get("url") || "https://example.com";
  const events = buildMockAuditEvents(targetUrl);

  const encoder = new TextEncoder();

  const stream = new ReadableStream({
    async start(controller) {
      for (const event of events) {
        const payload =
          event.type === "status"
            ? { ...event, timestamp: new Date().toISOString() }
            : event;

        controller.enqueue(
          encoder.encode(`data: ${JSON.stringify(payload)}\n\n`)
        );

        const delay = event.type === "issue" ? 650 : 500;
        await new Promise((resolve) => setTimeout(resolve, delay));
      }
      controller.close();
    },
  });

  return new Response(stream, {
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive",
    },
  });
}
