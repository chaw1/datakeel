import { Icon } from "../../components/Icon";
import { Badge } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { TraceList } from "../traces/TraceList";

import type { ModelCallTrace } from "../../api/types";
import type { MessageKey } from "../../i18n/en";

const callTypes = {
  conversation: "byConversation",
  extraction: "tracePolishExtraction",
  intent_classifier: "tracePolishClassifier",
  transcription: "tracePolishTranscription",
} satisfies Record<ModelCallTrace["call_type"], MessageKey>;

export function CallChain({ traces }: { traces: ModelCallTrace[] }) {
  const { t } = useI18n();
  if (!traces.length) return <TraceList traces={traces} />;
  const conversations = new Map<string, ModelCallTrace[]>();
  for (const call of traces) {
    const owner = call.accounting_conversation_id ?? call.conversation_id;
    const group = conversations.get(owner);
    if (group) group.push(call);
    else conversations.set(owner, [call]);
  }
  return (
    <div className="harness-chains">
      {Array.from(conversations, ([owner, calls], index) => (
        <details
          key={owner}
          className="harness-chain"
          aria-label={t("conversationLabel", { id: owner })}
          open={traces.length <= 4 || (index === 0 && calls.length <= 4)}
        >
          <summary>
            <Icon name="chevron" size={16} />
            <span>{t("conversationLabel", { id: owner })}</span>
            <span className="harness-chain-count">
              {t("agentModelCalls", { count: calls.length })}
            </span>
          </summary>
          <ol>
            {calls.map((call) => (
              <li key={call.id} data-delegated={call.depth > 0}>
                <div className="harness-call-context">
                  <Badge tone="neutral">{t(callTypes[call.call_type])}</Badge>
                  {call.parent_tool_call_id && (
                    <span>
                      {t("tracePolishParent")}{" "}
                      <code>{call.parent_tool_call_id}</code>
                    </span>
                  )}
                </div>
                <TraceList traces={[call]} />
              </li>
            ))}
          </ol>
        </details>
      ))}
    </div>
  );
}
