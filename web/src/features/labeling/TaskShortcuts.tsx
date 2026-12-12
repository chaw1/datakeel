import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";

import { Button } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { altKeyName } from "./platformKeys";

import type { MessageKey } from "../../i18n/en";

const guidance: Partial<Record<string, MessageKey>> = {
  box: "wbEditorBoxHint",
  bbox: "wbEditorBoxHint",
  polygon: "wbEditorPolygonHint",
  keypoints: "wbEditorKeypointHint",
  segment: "wbSegmentKeys",
  classification: "wbEditorClassificationHint",
  text_span: "wbEditorSpanHint",
  span: "wbEditorSpanHint",
};

/** Keep keyboard input inside help out of the task submission handler. */
export function TaskShortcuts({
  components,
  personal,
  onClose,
}: {
  components: readonly string[];
  personal: boolean;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const { t } = useI18n();
  const alt = altKeyName();
  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    const previous = document.activeElement;
    if (typeof node.showModal === "function") node.showModal();
    else node.setAttribute("open", "");
    return () => {
      if (typeof node.close === "function") node.close();
      if (previous instanceof HTMLElement)
        previous.focus({ preventScroll: true });
    };
  }, []);
  return createPortal(
    <dialog
      className="wb-shortcuts"
      ref={dialog}
      aria-label={t("wbShortcuts")}
      onCancel={onClose}
    >
      <header>
        <h2>{t("wbShortcuts")}</h2>
        <Button
          onClick={onClose}
          variant="ghost"
          icon="close"
          aria-label={t("wbClose")}
        />
      </header>
      <dl>
        {[
          [t("wbSave"), "Ctrl/⌘ + S"],
          [t(personal ? "wbSubmitPersonal" : "wbSubmit"), "Ctrl/⌘ + Enter"],
          [t("wbUndo"), "Ctrl/⌘ + Z"],
          [t("wbRedo"), "Ctrl/⌘ + Shift + Z"],
          [t("wbPrevious"), alt + " + P"],
          [t("wbNext"), alt + " + N"],
        ].map(([action, keys]) => (
          <div key={action}>
            <dt>{action}</dt>
            <dd>
              <kbd>{keys}</kbd>
            </dd>
          </div>
        ))}
      </dl>
      {components.some((item) =>
        ["box", "bbox", "polygon", "keypoints"].includes(item),
      ) && <p>{t("wbEditorPanHint", { alt })}</p>}
      {components.map((item) => {
        const key = guidance[item];
        return key && <p key={item}>{t(key)}</p>;
      })}
    </dialog>,
    document.body,
  );
}
