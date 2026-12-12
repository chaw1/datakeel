import { useState } from "react";

import { Badge, Button, Input, Select } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { date } from "../../lib/format";
import { useCompositionGuard } from "../../lib/useCompositionGuard";

import { BudgetFields } from "./BudgetFields";

import type {
  Conversation,
  ConversationCreate,
  Dataset,
} from "../../api/types";

export function ConversationSidebar({
  conversations,
  datasets,
  selectedId,
  startHere = false,
  datasetId,
  creating,
  disabled,
  query = "",
  onQueryChange,
  onSelect,
  onCreate,
}: {
  conversations: Conversation[];
  datasets: Dataset[];
  selectedId: string;
  startHere?: boolean;
  datasetId: string;
  creating: boolean;
  disabled: boolean;
  query?: string;
  onQueryChange?: (value: string) => void;
  onSelect: (id: string) => void;
  onCreate: (
    datasetId: string,
    dryRun: boolean,
    budget: ConversationCreate["budget"],
  ) => void;
}) {
  const { t, locale } = useI18n();
  const isComposing = useCompositionGuard();
  const [scope, setScope] = useState<string | null>(null);
  const selectedDataset = datasets.find(
    (item) => item.id === (scope ?? datasetId),
  );
  const [dryRun, setDryRun] = useState(false);
  const [budget, setBudget] = useState<
    NonNullable<ConversationCreate["budget"]>
  >({
    conversation_tokens: 100000,
    daily_tokens: 1000000,
    conversation_usd: "1",
    daily_usd: "10",
  });
  return (
    <aside className="card ui-surface conversation-sidebar">
      <h2>{t(startHere ? "noConversations" : "conversations")}</h2>
      <label htmlFor="conversation-dataset">{t("conversationDataset")}</label>
      <Select
        id="conversation-dataset"
        value={selectedDataset?.id ?? ""}
        disabled={disabled || creating}
        onChange={(event) => {
          setScope(event.target.value);
        }}
        onBlur={(event) => {
          setScope(event.target.value);
        }}
      >
        <option value="">{t("noDatasetScope")}</option>
        {datasets.map((dataset) => (
          <option key={dataset.id} value={dataset.id}>
            {dataset.name}
          </option>
        ))}
      </Select>
      <label className="dry-run-toggle">
        <input
          type="checkbox"
          checked={dryRun}
          disabled={disabled || creating}
          onChange={(event) => {
            setDryRun(event.target.checked);
          }}
        />
        {t("dryRun")}
      </label>
      <p className="muted small">{t("dryRunExplanation")}</p>
      <BudgetFields
        value={budget}
        onChange={setBudget}
        disabled={disabled || creating}
      />
      {startHere && (
        <div className="agent-start-summary" aria-live="polite">
          <strong>{selectedDataset?.name ?? t("noDatasetScope")}</strong>
          <Badge>{t(dryRun ? "dryRun" : "liveActions")}</Badge>
        </div>
      )}
      <Button
        variant="primary"
        disabled={disabled || creating}
        onKeyDown={(event) => {
          if (isComposing(event.nativeEvent)) event.preventDefault();
        }}
        onClick={() => {
          if (!isComposing())
            onCreate(selectedDataset?.id ?? "", dryRun, budget);
        }}
      >
        {t(creating ? "agentWorking" : "newConversation")}
      </Button>
      {!startHere && onQueryChange && (
        <Input
          type="search"
          aria-label={t("conversationSearch")}
          placeholder={t("conversationSearch")}
          value={query}
          disabled={disabled}
          onChange={(event) => {
            onQueryChange(event.target.value);
          }}
        />
      )}
      <nav aria-label={t("conversations")} className="conversation-list">
        {conversations.map((conversation) => (
          <button
            key={conversation.id}
            className={conversation.id === selectedId ? "active" : ""}
            aria-current={conversation.id === selectedId ? "page" : undefined}
            disabled={disabled}
            onKeyDown={(event) => {
              if (isComposing(event.nativeEvent)) event.preventDefault();
            }}
            onClick={() => {
              if (!isComposing()) onSelect(conversation.id);
            }}
          >
            <span>
              {conversation.messages
                .find((message) => message.role === "user")
                ?.content.slice(0, 70) ||
                t("conversationLabel", { id: conversation.id.slice(0, 8) })}
            </span>
            <small>{date(conversation.created_at, locale)}</small>
            <span>
              <small>
                {t("conversationTurns", { count: conversation.turns })}
              </small>{" "}
              {!!conversation.pending_plans?.length && (
                <Badge tone="warn">
                  {t("conversationPendingPlans", {
                    count: conversation.pending_plans.length,
                  })}
                </Badge>
              )}
            </span>
          </button>
        ))}
      </nav>
      {!startHere && !conversations.length && (
        <p className="muted small">{t("noConversations")}</p>
      )}
    </aside>
  );
}
