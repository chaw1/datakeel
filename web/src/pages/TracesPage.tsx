import { useState } from "react";

import { ResourceState } from "../components/ResourceState";
import { Button, PageHeader, Select, Surface } from "../components/ui";
import { CostTable } from "../features/traces/CostTable";
import { EvalHistoryPanel } from "../features/traces/EvalHistoryPanel";
import { OpsOverview } from "../features/traces/OpsOverview";
import { TraceList } from "../features/traces/TraceList";
import { useI18n } from "../i18n/useI18n";
import { useResource } from "../lib/useResource";

import type { Conversation, CostSummary, ModelCallTrace } from "../api/types";

export function TracesPage({
  conversationId,
  onConversation,
}: {
  conversationId: string;
  onConversation: (id: string) => void;
}) {
  const { t } = useI18n();
  const [revision, setRevision] = useState(0);
  const [group, setGroup] = useState<CostSummary["group_by"]>("conversation");
  const conversations = useResource<Conversation[]>("/api/agent/conversations");
  const traces = useResource<ModelCallTrace[]>(
    `/api/harness/traces${conversationId ? `?conversation_id=${encodeURIComponent(conversationId)}` : ""}`,
  );
  const costs = useResource<CostSummary[]>(
    `/api/harness/costs?group_by=${group}`,
  );
  function refresh() {
    setRevision((value) => value + 1);
    conversations.reload();
    traces.reload();
    costs.reload();
  }
  return (
    <>
      <PageHeader
        title={t("pageCount", {
          name: t("tracesNav"),
          count: traces.value?.length ?? 0,
        })}
        actions={
          <Button icon="refresh" onClick={refresh}>
            {t("refresh")}
          </Button>
        }
      />
      <OpsOverview
        key={`ops:${String(revision)}`}
        conversationId={conversationId}
      />
      <EvalHistoryPanel key={`eval:${String(revision)}`} />
      <Surface as="section" className="cost-summary">
        <div className="card-heading">
          <h2>{t("costSummary")}</h2>
          <Select
            aria-label={t("groupCostsBy")}
            value={group}
            onChange={(event) => {
              setGroup(event.target.value as CostSummary["group_by"]);
            }}
            onBlur={(event) => {
              setGroup(event.target.value as CostSummary["group_by"]);
            }}
          >
            <option value="conversation">{t("byConversation")}</option>
            <option value="day">{t("byDay")}</option>
            <option value="model">{t("byModel")}</option>
          </Select>
        </div>
        <ResourceState {...costs} onRetry={costs.reload} />
        {costs.value && (
          <CostTable costs={costs.value} onConversation={onConversation} />
        )}
      </Surface>
      <div className="section-heading trace-heading">
        <h2>
          {t("modelCalls")}
          {traces.value && (
            <span className="count-pill">{traces.value.length}</span>
          )}
        </h2>
        <Select
          aria-label={t("traceConversation")}
          value={conversationId}
          onChange={(event) => {
            onConversation(event.target.value);
          }}
          onBlur={(event) => {
            onConversation(event.target.value);
          }}
        >
          <option value="">{t("allConversations")}</option>
          {conversations.value?.map((conversation) => (
            <option value={conversation.id} key={conversation.id}>
              {conversation.messages
                .find((message) => message.role === "user")
                ?.content.slice(0, 55) || conversation.id}
            </option>
          ))}
        </Select>
      </div>
      <ResourceState
        loading={false}
        error={conversations.error}
        onRetry={conversations.reload}
      />
      <ResourceState {...traces} onRetry={traces.reload} />
      {traces.value && <TraceList traces={traces.value} />}
    </>
  );
}
