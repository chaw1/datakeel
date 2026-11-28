import { lazy } from "react";

import type { LineageTarget, OperationPage } from "./navigation";
import type { Dataset } from "../api/types";

const ActionRunsPage = lazy(() =>
  import("../pages/ActionRunsPage").then((module) => ({
    default: module.ActionRunsPage,
  })),
);

const AgentPage = lazy(() =>
  import("../pages/AgentPage").then((module) => ({
    default: module.AgentPage,
  })),
);

const ApprovalsPage = lazy(() =>
  import("../pages/ApprovalsPage").then((module) => ({
    default: module.ApprovalsPage,
  })),
);

const AskPage = lazy(() =>
  import("../pages/AskPage").then((module) => ({ default: module.AskPage })),
);

const CatalogPage = lazy(() =>
  import("../pages/CatalogPage").then((module) => ({
    default: module.CatalogPage,
  })),
);

const CustomOperatorsPage = lazy(() =>
  import("../pages/CustomOperatorsPage").then((module) => ({
    default: module.CustomOperatorsPage,
  })),
);

const DataAssetsPage = lazy(() =>
  import("../pages/DataAssetsPage").then((module) => ({
    default: module.DataAssetsPage,
  })),
);

const EvidencePage = lazy(() =>
  import("../pages/EvidencePage").then((module) => ({
    default: module.EvidencePage,
  })),
);

const KnowledgeGraphPage = lazy(() =>
  import("../pages/KnowledgeGraphPage").then((module) => ({
    default: module.KnowledgeGraphPage,
  })),
);

const MemoryPage = lazy(() =>
  import("../pages/MemoryPage").then((module) => ({
    default: module.MemoryPage,
  })),
);

const OntologyPage = lazy(() =>
  import("../pages/OntologyPage").then((module) => ({
    default: module.OntologyPage,
  })),
);

const StandardsPage = lazy(() =>
  import("../pages/StandardsPage").then((module) => ({
    default: module.StandardsPage,
  })),
);

const TracesPage = lazy(() =>
  import("../pages/TracesPage").then((module) => ({
    default: module.TracesPage,
  })),
);

const WorkflowsPage = lazy(() =>
  import("../pages/WorkflowsPage").then((module) => ({
    default: module.WorkflowsPage,
  })),
);

export function OperationsWorkspace({
  page,
  onOpenReceipt,
  onDataChanged,
  datasets,
  datasetId,
  conversationId,
  onConversation,
  onTrace,
}: {
  page: OperationPage;
  datasets: Dataset[];
  datasetId: string;
  conversationId: string;
  onConversation: (id: string) => void;
  onTrace: (id: string) => void;
  onOpenReceipt: (target: LineageTarget) => void;
  onDataChanged: () => void;
}) {
  if (page === "data-assets")
    return (
      <DataAssetsPage
        onDataChanged={onDataChanged}
        onOpenReceipt={onOpenReceipt}
      />
    );
  if (page === "kg")
    return (
      <KnowledgeGraphPage
        datasets={datasets}
        datasetId={datasetId}
        onDataChanged={onDataChanged}
        onOpenReceipt={onOpenReceipt}
      />
    );
  if (page === "custom-operators")
    return (
      <CustomOperatorsPage
        datasets={datasets}
        onDataChanged={onDataChanged}
        onOpenReceipt={onOpenReceipt}
      />
    );
  if (page === "standards")
    return (
      <StandardsPage
        onOpenReceipt={onOpenReceipt}
        onDataChanged={onDataChanged}
      />
    );
  if (page === "memory") return <MemoryPage datasets={datasets} />;
  if (page === "workflows")
    return <WorkflowsPage datasets={datasets} onDataChanged={onDataChanged} />;
  if (page === "catalog")
    return (
      <CatalogPage
        onOpenReceipt={onOpenReceipt}
        onDataChanged={onDataChanged}
      />
    );
  if (page === "ask") return <AskPage onOpenReceipt={onOpenReceipt} />;
  if (page === "evidence")
    return (
      <EvidencePage
        datasets={datasets}
        datasetId={datasetId}
        onDataChanged={onDataChanged}
        onOpenReceipt={onOpenReceipt}
      />
    );
  if (page === "agent")
    return (
      <AgentPage
        datasets={datasets}
        datasetId={datasetId}
        conversationId={conversationId}
        onConversation={onConversation}
        onTrace={onTrace}
        onDataChanged={onDataChanged}
        onOpenReceipt={onOpenReceipt}
      />
    );
  if (page === "traces")
    return (
      <TracesPage
        conversationId={conversationId}
        onConversation={onConversation}
      />
    );
  if (page === "approvals")
    return (
      <ApprovalsPage
        onOpenReceipt={onOpenReceipt}
        onDataChanged={onDataChanged}
      />
    );
  if (page === "action-runs")
    return <ActionRunsPage onOpenReceipt={onOpenReceipt} />;
  return <OntologyPage />;
}
