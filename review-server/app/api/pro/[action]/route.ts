import { env } from "cloudflare:workers";
import { handle } from "../../../../licensing/service.mjs";
export const dynamic = "force-dynamic";
export function POST(request: Request) {
  return handle(request, env);
}
export function GET(request: Request) {
  return handle(request, env);
}
