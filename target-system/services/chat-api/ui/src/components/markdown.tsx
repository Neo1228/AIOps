import { Check, Copy, ExternalLink } from "lucide-react";
import { useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { evidenceSrc } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

function safeHref(url?: string): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url, window.location.origin);
    if (parsed.origin === window.location.origin) return parsed.href;
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}

function CodeBlock({ children }: { children?: React.ReactNode }) {
  const ref = useRef<HTMLPreElement>(null);
  const [copied, setCopied] = useState(false);
  return (
    <div className="group relative my-3 overflow-hidden rounded-lg border bg-black/30">
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className="absolute right-1.5 top-1.5 h-7 w-7 opacity-0 transition-opacity group-hover:opacity-100"
        onClick={async () => {
          await navigator.clipboard.writeText(ref.current?.textContent || "");
          setCopied(true);
          setTimeout(() => setCopied(false), 1200);
        }}
      >
        {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
      </Button>
      <pre ref={ref} className="overflow-auto p-3 pr-9 text-xs leading-6">
        {children}
      </pre>
    </div>
  );
}

export function Markdown({ content }: { content: string }) {
  return (
    <div className="chat-prose">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
          a: ({ href, children }) => {
            const safe = safeHref(href);
            return safe ? (
              <a href={safe} target="_blank" rel="noopener noreferrer">
                {children}
              </a>
            ) : (
              <span>{children}</span>
            );
          },
          img: ({ src, alt }) => {
            const normalized = evidenceSrc(typeof src === "string" ? src : undefined);
            if (!normalized) return null;
            return (
              <Card className="my-3 overflow-hidden bg-black/20">
                <CardHeader className="flex-row items-center justify-between space-y-0 border-b px-3 py-2">
                  <CardTitle className="truncate text-xs">{alt === "Metrics" ? "Grafana 지표" : alt === "Trace" ? "Tempo 추적" : alt || "증거"}</CardTitle>
                  <a href={normalized} target="_blank" rel="noopener noreferrer" className="text-muted-foreground hover:text-foreground" aria-label="원본" title="원본">
                    <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                </CardHeader>
                <CardContent className="p-0">
                  <a href={normalized} target="_blank" rel="noopener noreferrer">
                    <img className="evidence" src={normalized} alt={alt || "증거"} loading="lazy" />
                  </a>
                </CardContent>
              </Card>
            );
          },
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
