import { useEffect, useState } from "react";

import { Icon } from "../../components/Icon";
import { Select } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { date, shortId } from "../../lib/format";
import { objectHref } from "../object/navigation";

import type { Version } from "../../api/types";

function SnapshotFingerprint({ version }: { version: Version }) {
  const { t } = useI18n();
  const { manifest, file_count } = version;
  const complete = manifest.length === file_count;
  const [result, setResult] = useState<{
    manifest: Version["manifest"];
    digest: string;
  } | null>(null);
  const hash = complete && result?.manifest === manifest ? result.digest : null;
  useEffect(() => {
    if (!complete) return;
    let active = true;
    async function calculate() {
      try {
        const bytes = new TextEncoder().encode(JSON.stringify(manifest));
        const digest = await crypto.subtle.digest("SHA-256", bytes);
        if (active)
          setResult({
            manifest,
            digest: Array.from(new Uint8Array(digest), (byte) =>
              byte.toString(16).padStart(2, "0"),
            ).join(""),
          });
      } catch {
        if (active) setResult({ manifest, digest: "" });
      }
    }
    void calculate();
    return () => {
      active = false;
    };
  }, [manifest, complete]);
  return (
    <div role="status">
      {hash ? (
        <>
          <code>{hash}</code>
          <p>{t("vpSnapshotHashHint")}</p>
        </>
      ) : (
        <p>
          {t(
            !complete
              ? "vpIncompleteManifest"
              : hash === null
                ? "loadingData"
                : "vpHashUnavailable",
          )}
        </p>
      )}
    </div>
  );
}

export function SnapshotCard({
  datasetId,
  items,
  selectedId,
  baseline = false,
  onSelect,
}: {
  datasetId: string;
  items: Version[];
  selectedId: string;
  baseline?: boolean;
  onSelect: (id: string) => void;
}) {
  const { t, locale } = useI18n();
  const [inspect, setInspect] = useState(false);
  const version = items.find((item) => item.id === selectedId);
  return (
    <div className="version-snapshot-card" data-baseline={baseline}>
      <label>
        <span>
          <Icon name="layers" size={15} />
          {t(baseline ? "deliveryBaseline" : "deliveryCandidate")}
        </span>
        <Select
          value={selectedId}
          onChange={(event) => {
            onSelect(event.target.value);
          }}
        >
          {baseline && <option value="">{t("deliveryNoBaseline")}</option>}
          {selectedId && !version && (
            <option value={selectedId}>{shortId(selectedId)}</option>
          )}
          {items.map((item) => (
            <option key={item.id} value={item.id}>
              {t("deliveryVersionLabel", {
                id: shortId(item.id),
                count: item.file_count,
                date: date(item.created_at, locale),
              })}
            </option>
          ))}
        </Select>
      </label>
      {version && (
        <>
          <div className="version-snapshot-meta">
            <span>
              <strong>{version.file_count}</strong>{" "}
              {t("files", { count: version.file_count })}
            </span>
            <a
              href={objectHref({
                kind: "version",
                id: version.id,
                datasetId,
                tab: "facts",
              })}
            >
              {version.id}
            </a>
          </div>
          <details
            className="version-fingerprint"
            onToggle={(event) => {
              setInspect(event.currentTarget.open);
            }}
          >
            <summary>{t("vpSnapshotHash")}</summary>
            {inspect && (
              <SnapshotFingerprint key={version.id} version={version} />
            )}
          </details>
        </>
      )}
    </div>
  );
}
