import {
  ArrowUp,
  ArrowLeft,
  ChevronDown,
  Camera,
  Check,
  Copy,
  Download,
  ExternalLink,
  GitFork,
  MessageSquare,
  Paperclip,
  Plus,
  RotateCcw,
  Search,
  Square,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Toaster, toast } from "sonner";
import { Markdown } from "@/components/markdown";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Separator } from "@/components/ui/separator";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarInput,
  SidebarMenu,
  SidebarMenuAction,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarRail,
  SidebarTrigger,
  useSidebar,
} from "@/components/ui/sidebar";
import { useIsMobile } from "@/hooks/use-mobile";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { MESSAGE_MAX_CHARS, api, type Attachment, type Conversation, type Evidence, type Lineage, type Message, formatDateTime, formatLocal, titleFrom } from "@/lib/api";
import { cn } from "@/lib/utils";

type PendingMessage = Message & { pending?: boolean };

function statusLabel(status?: string) {
  switch (status) {
    case "ACCEPTED": return "접수됨";
    case "COMPLETED": return "완료";
    case "FAILED": return "실패";
    case "OUTCOME_UNKNOWN": return "결과 미확인";
    case "PENDING": return "대기";
    default: return status || "";
  }
}

function statusVariant(status?: string) {
  if (status === "COMPLETED") return "success" as const;
  if (status === "FAILED" || status === "OUTCOME_UNKNOWN") return "destructive" as const;
  if (status === "PENDING") return "secondary" as const;
  return "outline" as const;
}

function SidebarBody(props: {
  conversations: Conversation[];
  conversationId: string | null;
  nextToken: string | null;
  trashMode: boolean;
  query: string;
  onQuery: (value: string) => void;
  onMore: () => void;
  onTrash: () => void;
  onExport: () => void;
  onImport: () => void;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
}) {
  const isMobile = useIsMobile();
  const { setOpenMobile } = useSidebar();
  const searchInput = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        searchInput.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <>
      <SidebarHeader>
        <div className="flex items-center gap-3 px-2 py-1.5 group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:px-0">
          <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg border border-white/20 bg-white text-[10px] font-bold text-black">AI</div>
          <div className="min-w-0 group-data-[collapsible=icon]:hidden">
            <div className="truncate text-sm font-semibold tracking-tight">AIOps</div>
            <div className="truncate text-[10px] text-sidebar-foreground/60">장애 대응</div>
          </div>
        </div>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup className="py-0 group-data-[collapsible=icon]:hidden">
          <SidebarInput ref={searchInput} value={props.query} onChange={(event) => props.onQuery(event.target.value)} placeholder="대화 검색  ⌘K" />
        </SidebarGroup>
        <SidebarGroup className="shrink-0">
          {props.trashMode && <SidebarGroupLabel>휴지통</SidebarGroupLabel>}
          <div className="flex flex-col gap-2">
            {groupConversations(props.conversations).map((group) => (
              <SidebarGroup key={group.label} className="p-0">
                <SidebarGroupLabel className="h-6 px-2 text-[11px] text-sidebar-foreground/60 group-data-[collapsible=icon]:hidden">{group.label}</SidebarGroupLabel>
                <SidebarGroupContent>
                  <SidebarMenu>
                    {group.items.map((conversation) => (
                      <SidebarMenuItem key={conversation.conversation_id}>
                        <SidebarMenuButton isActive={conversation.conversation_id === props.conversationId} onClick={() => { props.onSelect(conversation.conversation_id); setOpenMobile(false); }} tooltip={isMobile ? undefined : conversation.title || conversation.conversation_id.slice(0, 8)}>
                          <MessageSquare />
                          <span>{conversation.title || `대화 ${conversation.conversation_id.slice(0, 8)}`}</span>
                        </SidebarMenuButton>
                        <SidebarMenuAction showOnHover aria-label={props.trashMode ? "복원" : "삭제"} onClick={(event) => { event.stopPropagation(); props.onDelete(conversation.conversation_id); }}>
                          {props.trashMode ? <RotateCcw /> : <Trash2 />}
                        </SidebarMenuAction>
                      </SidebarMenuItem>
                    ))}
                  </SidebarMenu>
                </SidebarGroupContent>
              </SidebarGroup>
            ))}
            {props.conversations.length === 0 && <div className="px-2 py-6 text-center text-xs text-sidebar-foreground/60">{props.trashMode ? "휴지통이 비었습니다" : "대화가 없습니다"}</div>}
          </div>
        </SidebarGroup>
        {props.nextToken && (
          <SidebarGroup className="py-0 group-data-[collapsible=icon]:hidden">
            <SidebarMenu><SidebarMenuItem><SidebarMenuButton onClick={props.onMore} tooltip={isMobile ? undefined : "더 보기"} aria-label="더 보기" className="justify-center text-sidebar-foreground/60"><ChevronDown /></SidebarMenuButton></SidebarMenuItem></SidebarMenu>
          </SidebarGroup>
        )}
      </SidebarContent>
      <SidebarFooter className="gap-1 border-t border-sidebar-border/60">
        <div className="flex items-center justify-center gap-1 group-data-[collapsible=icon]:flex-col">
          <IconTip label={props.trashMode ? "대화 목록" : "휴지통"}>
            <Button variant="ghost" size="icon" className="h-7 w-7" onClick={props.onTrash} aria-label={props.trashMode ? "대화 목록" : "휴지통"}>
              <Trash2 className="h-3.5 w-3.5" />
            </Button>
          </IconTip>
          <IconTip label="내보내기"><Button variant="ghost" size="icon" className="h-7 w-7" onClick={props.onExport} aria-label="내보내기"><Download className="h-3.5 w-3.5" /></Button></IconTip>
          <IconTip label="가져오기"><Button variant="ghost" size="icon" className="h-7 w-7" onClick={props.onImport} aria-label="가져오기"><Upload className="h-3.5 w-3.5" /></Button></IconTip>
        </div>
      </SidebarFooter>
    </>
  );
}
function IconTip({ label, children }: { label: string; children: React.ReactElement }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  );
}

function EvidenceFigure({ label, description, src }: { label: string; description?: string; src: string }) {
  return (
    <Card className="overflow-hidden bg-black/20">
      <CardHeader className="flex-row items-start justify-between space-y-0 border-b px-3 py-2">
        <div className="min-w-0">
          <CardTitle className="truncate text-xs">{label}</CardTitle>
          {description && <CardDescription className="mt-0.5 text-[10px]">{description}</CardDescription>}
        </div>
        <div className="flex shrink-0 items-center gap-2 text-muted-foreground">
          <a href={src} download className="hover:text-foreground" aria-label="저장" title="저장"><Download className="h-3.5 w-3.5" /></a>
          <a href={src} target="_blank" rel="noopener noreferrer" className="hover:text-foreground" aria-label="원본" title="원본"><ExternalLink className="h-3.5 w-3.5" /></a>
        </div>
      </CardHeader>
      <CardContent className="p-0">
        <a href={src} target="_blank" rel="noopener noreferrer">
          <img src={src} alt={label} loading="lazy" className="block max-h-[420px] w-full object-cover object-top" />
        </a>
      </CardContent>
    </Card>
  );
}

function groupConversations(items: Conversation[]) {
  const now = new Date();
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startYesterday = startToday - 86_400_000;
  const groups: Array<{ label: string; items: Conversation[] }> = [
    { label: "오늘", items: [] },
    { label: "어제", items: [] },
    { label: "이전", items: [] },
  ];
  for (const item of items) {
    const created = new Date(item.created_at).getTime();
    const group = created >= startToday ? groups[0] : created >= startYesterday ? groups[1] : groups[2];
    group.items.push(item);
  }
  return groups.filter((group) => group.items.length > 0);
}

function MessageBubble({
  message,
  onFork,
  onRetry,
}: {
  message: PendingMessage;
  onFork: (id: string) => void;
  onRetry?: () => void;
}) {
  const isUser = message.role === "USER";
  const failed = message.status === "FAILED" || message.status === "OUTCOME_UNKNOWN";
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(message.content || message.error?.message || "");
      setCopied(true);
      setTimeout(() => setCopied(false), 1200);
    } catch {
      toast("복사하지 못했습니다");
    }
  };
  if (message.pending) {
    return (
      <div className="flex items-start gap-3" role="status" aria-label="응답 생성 중">
        <Avatar className="mt-0.5 border bg-secondary">
          <AvatarFallback>AI</AvatarFallback>
        </Avatar>
        <div className="min-w-0 flex-1 rounded-xl border bg-card/80 px-4 py-3 shadow-sm">
          <div className="flex items-center gap-2 text-xs text-muted-foreground"><span className="h-3 w-3 animate-spin rounded-full border-2 border-muted-foreground/30 border-t-foreground" /> 분석 중</div>
          <div className="mt-3 grid gap-2"><Skeleton className="h-2.5 w-3/4" /><Skeleton className="h-2.5 w-1/2" /></div>
        </div>
      </div>
    );
  }
  const time = new Date(message.created_at).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" });
  return (
    <div className={cn("group flex items-start gap-3", isUser && "flex-row-reverse")}>
      <Avatar className={cn("mt-1 shrink-0 border", isUser ? "border-primary/40" : "border-border")}>
        <AvatarFallback className={cn(isUser ? "bg-primary text-primary-foreground" : "bg-secondary")}>{isUser ? "ME" : "AI"}</AvatarFallback>
      </Avatar>
      <div className={cn("min-w-0", isUser ? "max-w-[calc(100%-3rem)]" : "flex-1")}>
        <div className={cn("mb-1 flex items-center gap-2 text-[11px] text-muted-foreground", isUser && "justify-end")}>
          <span className="font-medium text-foreground/70">{isUser ? "사용자" : "AIOps"}</span>
          <span>{time}</span>
          {failed && <Badge variant={statusVariant(message.status)} className="px-1.5 py-0 text-[10px] font-normal">{statusLabel(message.status)}</Badge>}
        </div>
        <div className={cn("rounded-xl px-4 py-3 text-sm shadow-sm [overflow-wrap:anywhere] [word-break:keep-all]", isUser ? "ml-auto w-fit max-w-full whitespace-pre-wrap bg-primary text-primary-foreground" : "border bg-card/80")}>
          {isUser ? message.content : message.content ? <Markdown content={message.content} /> : message.error?.message || "(응답 없음)"}
        </div>
        <div className={cn("mt-1.5 flex items-center gap-1 transition-opacity md:opacity-0 md:focus-within:opacity-100 md:group-hover:opacity-100", failed && "md:opacity-100", isUser && "justify-end")}>
          <IconTip label={copied ? "복사됨" : "복사"}>
            <Button variant="ghost" size="icon" className="h-7 w-7" aria-label="복사" onClick={() => void copy()}>
              {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
            </Button>
          </IconTip>
          {failed && onRetry && (
            <IconTip label="재시도">
              <Button variant="ghost" size="icon" className="h-7 w-7" aria-label="재시도" onClick={onRetry}>
                <RotateCcw className="h-3.5 w-3.5" />
              </Button>
            </IconTip>
          )}
          {!isUser && message.status === "COMPLETED" && (
            <IconTip label="이 메시지에서 분기">
              <Button variant="ghost" size="icon" className="h-7 w-7" aria-label="이 메시지에서 분기" onClick={() => onFork(message.message_id)}>
                <GitFork className="h-3.5 w-3.5" />
              </Button>
            </IconTip>
          )}
        </div>
      </div>
    </div>
  );
}

export default function App() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<PendingMessage[]>([]);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [lineage, setLineage] = useState<Lineage | null>(null);
  const [nextToken, setNextToken] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [trashMode, setTrashMode] = useState(false);
  const [sending, setSending] = useState(false);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [evidence, setEvidence] = useState<Evidence | null>(null);
  const [evidenceError, setEvidenceError] = useState("");
  const [evidenceLoading, setEvidenceLoading] = useState(false);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [preview, setPreview] = useState<{ title: string; content: string } | null>(null);
  const [attachmentsOpen, setAttachmentsOpen] = useState(false);
  const [attachmentQuery, setAttachmentQuery] = useState("");
  const [attachmentResults, setAttachmentResults] = useState<Array<{ filename: string; snippet: string }>>([]);
  const [text, setText] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const importRef = useRef<HTMLInputElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const evidenceSeq = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const scrollBehavior = useRef<ScrollBehavior>("auto");
  const booted = useRef(false);

  const active = useMemo(() => conversations.find((item) => item.conversation_id === conversationId), [conversations, conversationId]);

  async function loadConversations(reset = true, pageToken: string | null = null) {
    try {
      const body = await api.listConversations({ trash: trashMode, q: query, pageToken: reset ? null : pageToken });
      setConversations((current) => (reset ? body.items : [...current, ...body.items]));
      setNextToken(body.next_page_token);
      return body.items;
    } catch (error) {
      toast(`대화 목록 실패: ${(error as Error).message}`);
      return [];
    }
  }

  async function selectConversation(id: string) {
    scrollBehavior.current = "auto";
    setConversationId(id);
    setMessages([]);
    setLoadingMessages(true);
    try {
      const [page, nextLineage, nextAttachments] = await Promise.all([api.messages(id), api.lineage(id), api.attachments(id)]);
      setMessages(page.items);
      setLineage(nextLineage);
      setAttachments(nextAttachments.items);
    } catch (error) {
      toast(`대화 조회 실패: ${(error as Error).message}`);
    } finally {
      setLoadingMessages(false);
    }
  }

  function newDraft() {
    scrollBehavior.current = "auto";
    abortRef.current?.abort();
    setConversationId(null);
    setMessages([]);
    setLineage(null);
    setAttachments([]);
    setTrashMode(false);
    textareaRef.current?.focus();
  }

  /** 서버 대화는 첫 전송 또는 첨부 시점에 생성한다. 제목은 생성 시점에만 지정 가능. */
  async function createConversation(title?: string) {
    try {
      const created = await api.createConversation(title);
      setConversations((current) => [created, ...current.filter((item) => item.conversation_id !== created.conversation_id)]);
      setConversationId(created.conversation_id);
      setLineage({ parent: null, children: [] });
      setAttachments([]);
      return created.conversation_id;
    } catch (error) {
      toast(`대화 생성 실패: ${(error as Error).message}`);
      return null;
    }
  }

  useEffect(() => {
    if (booted.current) return;
    booted.current = true;
    void loadConversations(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!booted.current) return;
    const timer = window.setTimeout(() => void loadConversations(true), 220);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, trashMode]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: scrollBehavior.current, block: "end" });
  }, [messages, sending, loadingMessages]);

  async function sendMessage(override?: string) {
    const content = (override ?? text).trim();
    if (!content || sending || trashMode) return;
    let id = conversationId;
    if (!id) id = await createConversation(titleFrom(content));
    if (!id) return;
    if (override === undefined) {
      setText("");
      requestAnimationFrame(resizeTextarea);
    }
    scrollBehavior.current = "smooth";
    setSending(true);
    const pendingId = `pending-${crypto.randomUUID()}`;
    const controller = new AbortController();
    abortRef.current = controller;
    const pending: PendingMessage = {
      message_id: pendingId,
      conversation_id: id,
      role: "ASSISTANT",
      status: "PENDING",
      content: null,
      created_at: new Date().toISOString(),
      pending: true,
    };
    setMessages((current) => [
      ...current,
      { message_id: `user-${crypto.randomUUID()}`, conversation_id: id!, role: "USER", status: "ACCEPTED", content, created_at: new Date().toISOString() },
      pending,
    ]);
    try {
      const response = await api.sendMessage(id, content, controller.signal);
      setMessages((current) => current.map((message) => (message.message_id === pendingId ? response.assistant_message : message)));
      void loadConversations(true);
    } catch (error) {
      if ((error as Error).name === "AbortError") {
        // 서버의 Agent Run은 계속될 수 있으므로 저장된 결과로 다시 동기화한다.
        setMessages((current) => current.filter((message) => message.message_id !== pendingId));
        toast("응답 대기를 중단했습니다");
        window.setTimeout(() => {
          void api.messages(id!).then((page) => setMessages((current) => (current.some((m) => m.pending) ? current : page.items))).catch(() => undefined);
        }, 3000);
      } else {
        setMessages((current) =>
          current.map((message) =>
            message.message_id === pendingId
              ? { ...message, pending: false, status: "FAILED", content: null, error: { message: (error as Error).message } }
              : message,
          ),
        );
      }
    } finally {
      abortRef.current = null;
      setSending(false);
      textareaRef.current?.focus();
    }
  }

  function stopSending() {
    abortRef.current?.abort();
  }

  function retryFrom(messageId: string) {
    const index = messages.findIndex((message) => message.message_id === messageId);
    for (let i = index - 1; i >= 0; i--) {
      if (messages[i].role === "USER" && messages[i].content) {
        void sendMessage(messages[i].content!);
        return;
      }
    }
  }

  async function deleteConversation(id: string) {
    try {
      if (trashMode) await api.restoreConversation(id);
      else await api.deleteConversation(id);
      const remaining = conversations.filter((item) => item.conversation_id !== id);
      setConversations(remaining);
      if (!trashMode && conversationId === id) newDraft();
    } catch (error) {
      toast(`대화 ${trashMode ? "복원" : "삭제"} 실패: ${(error as Error).message}`);
    }
  }

  async function forkMessage(messageId: string) {
    if (!conversationId) return;
    try {
      const created = await api.fork(conversationId, messageId);
      await loadConversations(true);
      await selectConversation(created.conversation_id);
      toast("대화를 분기했습니다");
    } catch (error) {
      toast(`분기 실패: ${(error as Error).message}`);
    }
  }

  async function uploadAttachment(file: File) {
    const id = conversationId || (await createConversation(titleFrom(file.name)));
    if (!id) return;
    try {
      await api.uploadAttachment(id, file);
      const body = await api.attachments(id);
      setAttachments(body.items);
      toast("첨부를 추가했습니다");
    } catch (error) {
      toast((error as Error).message);
    }
  }

  async function deleteAttachment(attachmentId: string) {
    if (!conversationId) return;
    try {
      await api.deleteAttachment(conversationId, attachmentId);
      setAttachments((current) => current.filter((item) => item.attachment_id !== attachmentId));
    } catch (error) {
      toast(`첨부 삭제 실패: ${(error as Error).message}`);
    }
  }

  async function previewAttachment(attachmentId: string) {
    if (!conversationId) return;
    try {
      const body = await api.attachment(conversationId, attachmentId);
      setPreview({ title: body.filename, content: body.content });
    } catch (error) {
      toast(`첨부 조회 실패: ${(error as Error).message}`);
    }
  }

  async function searchAttachments() {
    if (!conversationId || !attachmentQuery.trim()) return;
    try {
      const body = await api.searchAttachments(conversationId, attachmentQuery.trim());
      setAttachmentResults(body.items);
    } catch (error) {
      toast(`첨부 검색 실패: ${(error as Error).message}`);
    }
  }

  async function showEvidence(fromValue?: string, toValue?: string) {
    const seq = ++evidenceSeq.current;
    setEvidenceLoading(true);
    setEvidenceError("");
    try {
      const item = await api.latestEvidence(
        fromValue ? new Date(fromValue).toISOString() : undefined,
        toValue ? new Date(toValue).toISOString() : undefined,
      );
      if (seq !== evidenceSeq.current) return;
      setEvidence(item);
      if (!fromValue && !toValue) {
        setFrom(formatLocal(item.from_ms));
        setTo(formatLocal(item.to_ms));
      }
    } catch (error) {
      if (seq !== evidenceSeq.current) return;
      setEvidence(null);
      setEvidenceError((error as Error).message.includes("404") ? "해당 시간 범위의 증거가 없습니다." : `증거 조회 실패: ${(error as Error).message}`);
    } finally {
      if (seq === evidenceSeq.current) setEvidenceLoading(false);
    }
  }

  async function exportConversation() {
    if (!conversationId) return;
    try {
      const payload = await api.exportConversation(conversationId);
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `conversation-${conversationId.slice(0, 8)}.json`;
      link.click();
      URL.revokeObjectURL(link.href);
    } catch (error) {
      toast(`내보내기 실패: ${(error as Error).message}`);
    }
  }

  async function importConversation(file: File) {
    try {
      const document = JSON.parse(await file.text()) as {
        conversation?: { workspace_id?: string; agent_id?: string; title?: string };
        messages?: Array<{ role: string; content: string }>;
        attachments?: Array<{ filename: string; media_type: string; content: string }>;
      };
      const created = await api.importConversation({
        workspace_id: document.conversation?.workspace_id || "00000000-0000-4000-8000-000000000001",
        agent_id: document.conversation?.agent_id || "00000000-0000-4000-8000-000000000101",
        title: document.conversation?.title || "가져온 대화",
        messages: (document.messages || [])
          .filter((message) => message.role === "USER" || message.role === "ASSISTANT")
          .map((message) => ({ role: message.role.toLowerCase(), content: message.content })),
        attachments: (document.attachments || []).map((attachment) => ({
          filename: attachment.filename,
          media_type: attachment.media_type,
          content: attachment.content,
        })),
      });
      setTrashMode(false);
      await loadConversations(true);
      await selectConversation(created.conversation_id);
      toast("대화를 가져왔습니다");
    } catch (error) {
      toast(`가져오기 실패: ${(error as Error).message}`);
    }
  }

  function openEvidence() {
    setEvidenceOpen(true);
    void showEvidence();
  }

  function resizeTextarea() {
    const node = textareaRef.current;
    if (!node) return;
    node.style.height = "auto";
    node.style.height = `${Math.min(node.scrollHeight, 168)}px`;
  }

  const sidebarProps = {
    conversations,
    conversationId,
    nextToken,
    trashMode,
    query,
    onQuery: setQuery,
    onMore: () => void loadConversations(false, nextToken),
    onTrash: () => {
      setTrashMode((value) => !value);
      setConversationId(null);
      setMessages([]);
      setLineage(null);
      setAttachments([]);
    },
    onExport: () => void exportConversation(),
    onImport: () => importRef.current?.click(),
    onSelect: (id: string) => void selectConversation(id),
    onDelete: (id: string) => void deleteConversation(id),
  };

  return (
    <SidebarProvider>
    <div className="flex h-dvh w-full overflow-hidden bg-background">
      <Sidebar collapsible="icon" variant="sidebar">
        <SidebarBody {...sidebarProps} />
        <SidebarRail />
      </Sidebar>

      <SidebarInset className="h-dvh min-w-0 overflow-hidden">
        <header className="flex h-14 shrink-0 items-center gap-2 border-b px-4 md:px-6">
          <SidebarTrigger className="-ml-1" />
          <IconTip label="새 대화">
            <Button variant="ghost" size="icon" className="h-8 w-8" onClick={newDraft} aria-label="새 대화">
              <Plus className="h-4 w-4" />
            </Button>
          </IconTip>
          <div className="min-w-0 flex-1">
            <h1 className="truncate text-sm font-semibold">{active?.title || (conversationId ? `대화 ${conversationId.slice(0, 8)}` : trashMode ? "휴지통" : "새 대화")}</h1>
          </div>
          <IconTip label="첨부">
            <Button variant="outline" size="icon" onClick={() => setAttachmentsOpen(true)} aria-label="첨부" className="relative">
              <Paperclip className="h-4 w-4" />
              {attachments.length > 0 && <span className="absolute -right-1 -top-1 grid h-4 min-w-4 place-items-center rounded-full bg-foreground px-1 text-[9px] font-semibold text-background">{attachments.length}</span>}
            </Button>
          </IconTip>
          <IconTip label="인프라 증거">
            <Button variant="outline" size="icon" onClick={openEvidence} aria-label="인프라 증거">
              <Camera className="h-4 w-4" />
            </Button>
          </IconTip>
        </header>

        <div className="flex min-h-0 flex-1 flex-col">
          {(lineage?.parent || (lineage?.children.length ?? 0) > 0) && (
            <div className="flex min-h-11 shrink-0 flex-wrap items-center gap-2 border-b px-4 py-1.5 md:px-6">
              {lineage?.parent && (
                <IconTip label="부모 대화">
                  <Button variant="outline" size="icon" className="h-7 w-7" onClick={() => void selectConversation(lineage.parent!.conversation_id)}>
                    <ArrowLeft className="h-3.5 w-3.5" />
                  </Button>
                </IconTip>
              )}
              {lineage?.children.map((child, index) => (
                <IconTip key={child.conversation_id} label={`분기 ${index + 1}`}>
                  <Button variant="outline" size="icon" className="h-7 w-7" onClick={() => void selectConversation(child.conversation_id)}>
                    <GitFork className="h-3.5 w-3.5" />
                  </Button>
                </IconTip>
              ))}
            </div>
          )}

          <ScrollArea className="min-h-0 flex-1 chat-scroll">
            <div className="mx-auto flex w-full max-w-3xl flex-col gap-5 px-4 py-6 md:px-6">
              {loadingMessages ? (
                <div className="grid gap-4" role="status" aria-label="대화 불러오는 중">
                  <Skeleton className="ml-auto h-10 w-2/5" />
                  <Skeleton className="h-24 w-4/5" />
                </div>
              ) : messages.length === 0 ? (
                <div className="flex flex-col items-center justify-center gap-3 py-24 text-center">
                  <div className="grid h-10 w-10 place-items-center rounded-xl border bg-card text-foreground"><MessageSquare className="h-4 w-4" /></div>
                  <p className="text-xs text-muted-foreground">{trashMode ? "대화를 선택하면 기록을 볼 수 있습니다." : "메시지를 입력하세요."}</p>
                </div>
              ) : (
                messages.map((message) => <MessageBubble key={message.message_id} message={message} onFork={(id) => void forkMessage(id)} onRetry={() => retryFrom(message.message_id)} />)
              )}
              <div ref={bottomRef} />
            </div>
          </ScrollArea>
        </div>

        <div className="shrink-0 border-t px-4 py-3 md:px-6">
          <form
            className="mx-auto flex max-w-3xl items-end gap-2 rounded-xl border bg-card p-2 focus-within:ring-1 focus-within:ring-ring"
            onSubmit={(event) => {
              event.preventDefault();
              void sendMessage();
            }}
          >
            <input
              ref={fileRef}
              type="file"
              accept=".txt,.md,text/plain,text/markdown"
              className="hidden"
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (file) void uploadAttachment(file);
              }}
            />
            <IconTip label="텍스트 첨부">
              <Button type="button" variant="ghost" size="icon" className="shrink-0" onClick={() => fileRef.current?.click()} aria-label="텍스트 첨부" disabled={trashMode}>
                <Paperclip className="h-4 w-4" />
              </Button>
            </IconTip>
            <Textarea
              ref={textareaRef}
              value={text}
              onChange={(event) => {
                setText(event.target.value);
                resizeTextarea();
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  void sendMessage();
                }
              }}
              placeholder={trashMode ? "휴지통에서는 입력할 수 없습니다" : "메시지를 입력하세요"}
              aria-label="메시지"
              maxLength={MESSAGE_MAX_CHARS}
              disabled={trashMode}
              className="max-h-[168px] min-h-9 flex-1 resize-none border-0 bg-transparent px-1 shadow-none focus-visible:ring-0"
              rows={1}
            />
            {sending ? (
              <IconTip label="응답 대기 중단">
                <Button type="button" size="icon" className="shrink-0" onClick={stopSending} aria-label="응답 대기 중단">
                  <Square className="h-3.5 w-3.5 fill-current" />
                </Button>
              </IconTip>
            ) : (
              <IconTip label="전송">
                <Button type="submit" size="icon" className="shrink-0" disabled={!text.trim() || trashMode} aria-label="전송">
                  <ArrowUp className="h-4 w-4" />
                </Button>
              </IconTip>
            )}
          </form>
          <div className="mx-auto mt-1.5 flex min-h-4 max-w-3xl justify-between text-[11px] text-muted-foreground">
            <span className="hidden md:inline">Enter 전송 · Shift+Enter 줄바꿈</span>
            {text.length >= MESSAGE_MAX_CHARS * 0.9 && <span className="ml-auto tabular-nums">{text.length.toLocaleString("ko-KR")} / {MESSAGE_MAX_CHARS.toLocaleString("ko-KR")}</span>}
          </div>
        </div>
      </SidebarInset>

      <Dialog open={evidenceOpen} onOpenChange={setEvidenceOpen}>
        <DialogContent className="flex max-h-[88dvh] flex-col" onOpenAutoFocus={(event) => event.preventDefault()}>
          <DialogHeader>
            <DialogTitle>인프라 증거</DialogTitle>
            <DialogDescription>Grafana 지표와 Tempo 추적을 시간 범위로 조회 · 브라우저 현지 시각</DialogDescription>
          </DialogHeader>
          <div className="flex flex-wrap items-end gap-2 px-5">
            <label className="grid gap-1 text-[11px] text-muted-foreground">시작<Input type="datetime-local" value={from} onChange={(event) => setFrom(event.target.value)} className="h-8 w-48 text-xs" /></label>
            <label className="grid gap-1 text-[11px] text-muted-foreground">끝<Input type="datetime-local" value={to} onChange={(event) => setTo(event.target.value)} className="h-8 w-48 text-xs" /></label>
            <IconTip label="범위 조회"><Button size="icon" onClick={() => void showEvidence(from, to)} aria-label="범위 조회"><Search className="h-4 w-4" /></Button></IconTip>
            <IconTip label="초기화"><Button size="icon" variant="ghost" onClick={() => { setFrom(""); setTo(""); void showEvidence(); }} aria-label="초기화"><RotateCcw className="h-4 w-4" /></Button></IconTip>
          </div>
          <ScrollArea className="min-h-0 flex-1 px-5 pb-5">
            {evidenceLoading ? (
              <div className="mt-4 space-y-2"><Skeleton className="h-4 w-40" /><Skeleton className="h-64 w-full" /></div>
            ) : evidenceError ? (
              <p className="mt-4 text-xs text-destructive">{evidenceError}</p>
            ) : evidence ? (
              <div className="mt-4 overflow-hidden rounded-lg border bg-card">
                <div className="flex items-center justify-between gap-2 border-b px-3 py-2 text-[11px] text-muted-foreground">
                  <span className="min-w-0 truncate">{formatDateTime(evidence.generated_at)}</span>
                  <div className="flex items-center gap-1">
                    {evidence.dashboard_url && (
                      <IconTip label="Grafana panel">
                        <Button variant="ghost" size="icon" className="h-6 w-6" asChild>
                          <a href={evidence.dashboard_url} target="_blank" rel="noopener noreferrer" aria-label="Grafana panel"><ExternalLink className="h-3 w-3" /></a>
                        </Button>
                      </IconTip>
                    )}
                    {evidence.trace_explore_url && (
                      <IconTip label="Tempo trace">
                        <Button variant="ghost" size="icon" className="h-6 w-6" asChild>
                          <a href={evidence.trace_explore_url} target="_blank" rel="noopener noreferrer" aria-label="Tempo trace"><ExternalLink className="h-3 w-3" /></a>
                        </Button>
                      </IconTip>
                    )}
                    <Badge variant="outline" title="추적 ID" className="whitespace-nowrap font-mono text-[10px]">{evidence.trace_id.slice(0, 8)}</Badge>
                  </div>
                </div>
                <div className="space-y-3 p-3">
                  <EvidenceFigure label={evidence.panel_title || "Grafana 지표"} description={evidence.panel_description} src={evidence.metrics_url} />
                  <EvidenceFigure label="Tempo 추적" description={evidence.trace_observation} src={evidence.trace_url} />
                </div>
              </div>
            ) : (
              <p className="mt-4 text-xs text-muted-foreground">증거를 조회합니다.</p>
            )}
          </ScrollArea>
        </DialogContent>
      </Dialog>

      <Dialog open={attachmentsOpen} onOpenChange={(open) => { setAttachmentsOpen(open); if (!open) { setAttachmentQuery(""); setAttachmentResults([]); } }}>
        <DialogContent className="max-w-xl">
          <DialogHeader>
            <DialogTitle>첨부</DialogTitle>
            <DialogDescription>대화 첨부의 내용을 확인하거나 검색합니다.</DialogDescription>
          </DialogHeader>
          <div className="flex gap-2 px-5">
            <Input value={attachmentQuery} onChange={(event) => setAttachmentQuery(event.target.value)} onKeyDown={(event) => event.key === "Enter" && (event.preventDefault(), void searchAttachments())} placeholder="첨부 내용 검색" />
            <IconTip label="검색"><Button size="icon" onClick={() => void searchAttachments()} aria-label="첨부 검색"><Search className="h-4 w-4" /></Button></IconTip>
          </div>
          <ScrollArea className="max-h-[58dvh] px-5 pb-5">
            <div className="mt-3 space-y-2">
              {attachments.length === 0 && <p className="py-8 text-center text-xs text-muted-foreground">첨부가 없습니다</p>}
              {attachments.map((attachment) => (
                <Card key={attachment.attachment_id} className="flex items-center justify-between gap-3 p-3">
                  <button type="button" className="min-w-0 flex-1 text-left" onClick={() => void previewAttachment(attachment.attachment_id)}>
                    <div className="truncate text-xs font-medium">{attachment.filename}</div>
                    <div className="mt-0.5 text-[10px] text-muted-foreground">{attachment.content_chars}자 · {attachment.media_type}</div>
                  </button>
                  <div className="flex items-center gap-1">
                    <IconTip label="삭제"><Button variant="ghost" size="icon" className="h-7 w-7" onClick={() => void deleteAttachment(attachment.attachment_id)} aria-label="첨부 삭제"><X className="h-3.5 w-3.5" /></Button></IconTip>
                  </div>
                </Card>
              ))}
              {attachmentResults.length > 0 && (
                <div className="mt-4 space-y-2 border-t pt-3">
                  <div className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground">검색 결과</div>
                  {attachmentResults.map((item) => (
                    <Card key={item.filename + item.snippet} className="p-3">
                      <div className="text-xs font-medium">{item.filename}</div>
                      <p className="mt-1 line-clamp-2 text-[11px] leading-5 text-muted-foreground">{item.snippet}</p>
                    </Card>
                  ))}
                </div>
              )}
            </div>
          </ScrollArea>
        </DialogContent>
      </Dialog>

      <Dialog open={!!preview} onOpenChange={(open) => !open && setPreview(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>{preview?.title || "첨부"}</DialogTitle><DialogDescription>텍스트 첨부 내용</DialogDescription></DialogHeader>
          <ScrollArea className="max-h-[60dvh] px-5 pb-5"><pre className="whitespace-pre-wrap break-words font-mono text-xs leading-6">{preview?.content}</pre></ScrollArea>
        </DialogContent>
      </Dialog>

      <input
        ref={importRef}
        type="file"
        accept="application/json"
        className="hidden"
        onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = "";
          if (file) void importConversation(file);
        }}
      />
      <Toaster theme="dark" position="top-center" />
    </div>
    </SidebarProvider>
  );
}
