import type { Conversation } from "../../api/types";

/** Only the latest root approval pause can be replanned; completed turns hide old cards. */
export function latestPausedPlan(conversation: Conversation) {
  const events = conversation.events.filter(
    (e) => !e.agent_path || e.agent_path === "main",
  );
  const pause = [...events].reverse().find((e) => e.event === "stopped");
  const index = pause ? events.indexOf(pause) : -1;
  if (
    index < 0 ||
    events[index].stop_reason !== "approval_required" ||
    events.slice(index + 1).some((e) => !["done", "route"].includes(e.event))
  )
    return;
  const plan = events
    .slice(0, index)
    .reverse()
    .find((e) => e.event === "plan")?.outcome?.plan;
  if (
    plan &&
    ["PREPARED", "REJECTED"].includes(plan.status) &&
    !events.slice(index).some((e) => e.outcome?.run?.status === "SUCCEEDED")
  )
    return plan;
}
