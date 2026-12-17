import { User } from "lucide-react";
import { AssistantResponse } from "@/components/chat/AssistantResponse";
import { formatDateTime } from "@/lib/format";
import type { MessageItem } from "@/types/api";

interface ChatMessageProps {
  message: MessageItem;
  onSelectFollowUp?: (question: string) => void;
  disableFollowUps?: boolean;
}

export function ChatMessage({
  message,
  onSelectFollowUp,
  disableFollowUps = false,
}: ChatMessageProps) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-2xl rounded-2xl rounded-br-xs border border-primary/30 bg-primary/15 px-4 py-2.5 text-sm text-foreground">
          <div className="mb-1 flex items-center gap-1.5 text-[11px] font-medium text-teal-800 dark:text-teal-300">
            <User className="h-3 w-3" />
            <span>You</span>
            <span className="opacity-75">• {formatDateTime(message.created_at)}</span>
          </div>
          <p className="whitespace-pre-wrap leading-relaxed">{message.content}</p>
        </div>
      </div>
    );
  }

  if (message.response) {
    return (
      <AssistantResponse
        response={message.response}
        onSelectFollowUp={onSelectFollowUp}
        disableFollowUps={disableFollowUps}
      />
    );
  }

  return (
    <div className="rounded-xl border border-border bg-card p-4 text-sm text-foreground">
      {message.content}
    </div>
  );
}
