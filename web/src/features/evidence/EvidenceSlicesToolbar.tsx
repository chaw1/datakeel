import { Button, Select } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import type { SliceEditor } from "./EvidenceSlicesEditor";
import type { SavedSlice, SliceErrorCode } from "./sliceSchema";

export function EvidenceSlicesToolbar({
  id,
  items,
  name,
  error,
  onRetry,
  onChoose,
  onLoad,
  onEdit,
}: {
  id: string;
  items: SavedSlice[];
  name: string;
  error: SliceErrorCode | null;
  onRetry: () => void;
  onChoose: (name: string) => void;
  onLoad: () => void;
  onEdit: (mode: SliceEditor["mode"]) => void;
}) {
  const { t } = useI18n();
  if (error)
    return (
      <div className="evidence-slice-actions">
        <Button size="sm" onClick={onRetry}>
          {t("evSlicesRetry")}
        </Button>
        {error === "storageCorrupt" && (
          <Button
            size="sm"
            id={id + "-reset"}
            onClick={() => {
              onEdit("reset");
            }}
          >
            {t("evSlicesConfirmReset")}
          </Button>
        )}
      </div>
    );
  return (
    <div className="evidence-slice-toolbar">
      <div className="evidence-slice-actions">
        <Button
          id={id + "-save"}
          size="sm"
          onClick={() => {
            onEdit("save");
          }}
        >
          {t("evSlicesSaveCurrent")}
        </Button>
        <Button
          id={id + "-import"}
          size="sm"
          variant="link"
          onClick={() => {
            onEdit("import");
          }}
        >
          {t("evSlicesImport")}
        </Button>
      </div>
      {items.length > 0 && (
        <div className="evidence-slice-actions">
          <Select
            id={id + "-select"}
            size="sm"
            aria-label={t("evSlicesSelect")}
            value={name}
            onChange={(event) => {
              onChoose(event.target.value);
            }}
          >
            {items.map((item) => (
              <option key={item.name} value={item.name}>
                {item.name}
              </option>
            ))}
          </Select>
          <Button size="sm" variant="primary" onClick={onLoad}>
            {t("evSlicesLoad")}
          </Button>
          {(
            [
              ["rename", "evSlicesRename"],
              ["export", "evSlicesExport"],
              ["delete", "evSlicesDelete"],
            ] as const
          ).map(([mode, key]) => (
            <Button
              id={id + "-" + mode}
              key={mode}
              size="sm"
              variant="link"
              onClick={() => {
                onEdit(mode);
              }}
            >
              {t(key)}
            </Button>
          ))}
        </div>
      )}
    </div>
  );
}
