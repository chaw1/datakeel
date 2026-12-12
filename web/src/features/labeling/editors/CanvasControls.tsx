import { Button } from "../../../components/ui";
import { useI18n } from "../../../i18n/useI18n";

/** Short visual labels keep the zoom controls reachable beside or below the image. */
export function CanvasControls({
  pan,
  status,
  onZoom,
  onFit,
  onPan,
}: {
  pan: boolean;
  status: string;
  onZoom: (factor: number) => void;
  onFit: () => void;
  onPan: () => void;
}) {
  const { t } = useI18n();
  return (
    <div
      className="wb-canvas-controls"
      role="group"
      aria-label={t("wbEditorView")}
    >
      <Button
        aria-label={t("wbEditorZoomIn")}
        title={t("wbEditorZoomIn")}
        onClick={() => {
          onZoom(1.25);
        }}
      >
        {t("wbZoomInShort")}
      </Button>
      <Button
        aria-label={t("wbEditorZoomOut")}
        title={t("wbEditorZoomOut")}
        onClick={() => {
          onZoom(0.8);
        }}
      >
        {t("wbZoomOutShort")}
      </Button>
      <Button
        aria-label={t("wbEditorFit")}
        title={t("wbEditorFit")}
        onClick={onFit}
      >
        {t("wbFitShort")}
      </Button>
      <Button
        aria-label={t("wbEditorPan")}
        title={t("wbEditorPan")}
        aria-pressed={pan}
        onClick={onPan}
      >
        {t("wbPanShort")}
      </Button>
      <output>{status}</output>
    </div>
  );
}
