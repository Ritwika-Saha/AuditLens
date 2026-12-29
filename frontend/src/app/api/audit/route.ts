import { NextResponse } from "next/server";

export async function POST(req: Request) {
  try {
    const body = (await req.json()) as { url?: string };
    const url = body.url?.trim();

    if (!url) {
      return NextResponse.json({ error: "URL is required" }, { status: 400 });
    }

    const jobId = `audit-${Date.now().toString(36)}`;
    const encodedUrl = encodeURIComponent(url);

    return NextResponse.json({
      job_id: jobId,
      stream_url: `/api/audit/${jobId}/stream?url=${encodedUrl}`,
    });
  } catch {
    return NextResponse.json({ error: "Invalid request body" }, { status: 400 });
  }
}
