import { Check, Copy, Download, Maximize2 } from "lucide-react";
import { useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { evidenceSrc } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";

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
        aria-label={copied ? "복사됨" : "코드 복사"}
        className="absolute right-1.5 top-1.5 h-7 w-7 bg-background/60 transition-opacity focus-visible:opacity-100 md:opacity-0 md:group-hover:opacity-100"
        onClick={async () => {
          await navigator.clipboard.writeText(ref.current?.textContent || "");
          setCopied(true);
          setTimeout(() => setCopied(false), 1200);
        }}
      >
        {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
      </Button>
      <pre ref={ref} className="!m-0 overflow-x-auto !rounded-none !bg-transparent !p-3 !pr-10 text-xs leading-6">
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
          table: ({ children }) => (
            <div className="my-3 overflow-x-auto rounded-md border">
              <table>{children}</table>
            </div>
          ),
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
            const label = alt === "Metrics" ? "Grafana 지표" : alt === "Trace" ? "Tempo 추적" : alt || "증거";
            return (
              <Dialog>
                <Card className="my-3 overflow-hidden bg-black/20">
                  <CardHeader className="flex-row items-center justify-between space-y-0 border-b px-3 py-2">
                    <CardTitle className="truncate text-xs">{label}</CardTitle>
                    <div className="flex items-center gap-1">
                      <a href={normalized} download className="text-muted-foreground hover:text-foreground" aria-label="저장" title="저장">
                        <Download className="h-3.5 w-3.5" />
                      </a>
                      <DialogTrigger asChild>
                        <Button variant="ghost" size="icon" className="h-7 w-7" aria-label="확대" title="확대">
                          <Maximize2 className="h-3.5 w-3.5" />
                        </Button>
                      </DialogTrigger>
                    </div>
                  </CardHeader>
                  <CardContent className="p-0">
                    <DialogTrigger asChild>
                      <button type="button" className="block w-full rounded-md focus:outline-none focus-visible:ring-1 focus-visible:ring-white/25" aria-label={`${label} 확대`}>
                        <img className="evidence" src={normalized} alt={label} loading="lazy" />
                      </button>
                    </DialogTrigger>
                  </CardContent>
                </Card>
                <DialogContent className="max-w-6xl p-0">
                  <DialogHeader className="px-5 py-4">
                    <DialogTitle className="text-sm">{label}</DialogTitle>
                    <DialogDescription>Grafana panel 원본</DialogDescription>
                  </DialogHeader>
                  <div className="overflow-auto bg-black/40 p-3">
                    <img src={normalized} alt={label} className="mx-auto max-h-[78dvh] w-auto max-w-full object-contain" />
                  </div>
                </DialogContent>
              </Dialog>
            );
          },
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
