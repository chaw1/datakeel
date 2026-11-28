import { ResourceState } from "../../components/ResourceState";

export function EvidenceQueryState({
  loading,
  error,
  onRetry,
}: {
  loading: boolean;
  error: string;
  onRetry: () => void;
}) {
  return (
    <div className="evidence-query-state" aria-busy={loading}>
      <ResourceState loading={loading} error={error} onRetry={onRetry} />
      {loading && (
        <div className="evidence-loading-rows" aria-hidden="true">
          {[0, 1, 2].map((row) => (
            <div key={row}>
              <span />
              <span />
              <span />
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
