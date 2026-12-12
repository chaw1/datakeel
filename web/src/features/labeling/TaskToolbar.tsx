import { Button } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { TaskShortcuts } from "./TaskShortcuts";

import type { useAnnotationSession } from "./session/useAnnotationSession";

export function TaskToolbar({
  editable,
  busy,
  personal,
  session,
  onNavigate,
  navigation,
  notice,
  onSubmit,
  help,
  setHelp,
  components,
}: {
  editable: boolean;
  busy: boolean;
  personal: boolean;
  session: ReturnType<typeof useAnnotationSession>;
  onNavigate: (direction: -1 | 0 | 1) => void;
  navigation: { previous: boolean; next: boolean };
  notice: string;
  onSubmit: () => void;
  help: boolean;
  setHelp: (value: boolean) => void;
  components: readonly string[];
}) {
  const { t } = useI18n();
  const submit = t(personal ? "wbSubmitPersonal" : "wbSubmit");
  return (
    <>
      <div className="wb-toolbar">
        <Button
          variant="ghost"
          title={t("wbBack")}
          aria-label={t("wbBack")}
          onClick={() => {
            onNavigate(0);
          }}
        >
          {t("wbBackShort")}
        </Button>
        <Button
          className="wb-previous"
          icon="chevron"
          title={t("wbPrevious")}
          aria-label={t("wbPrevious")}
          aria-keyshortcuts="Alt+P"
          disabled={!navigation.previous}
          onClick={() => {
            onNavigate(-1);
          }}
        />
        <Button
          icon="chevron"
          title={t("wbNext")}
          aria-label={t("wbNext")}
          aria-keyshortcuts="Alt+N"
          disabled={!navigation.next}
          onClick={() => {
            onNavigate(1);
          }}
        />
        <Button
          variant="ghost"
          aria-expanded={help}
          aria-haspopup="dialog"
          aria-label={t("wbShortcuts")}
          title={t("wbShortcuts")}
          onClick={() => {
            setHelp(!help);
          }}
        >
          {t("wbShortcutsShort")}
        </Button>
        {editable && (
          <>
            <Button
              className="wb-undo"
              aria-keyshortcuts="Meta+Z Control+Z"
              disabled={!session.canUndo || busy}
              onClick={session.undo}
            >
              {t("wbUndo")}
            </Button>
            <Button
              aria-keyshortcuts="Meta+Shift+Z Control+Shift+Z Control+Y"
              disabled={!session.canRedo || busy}
              onClick={session.redo}
            >
              {t("wbRedo")}
            </Button>
            <Button
              aria-label={t("wbSave")}
              title={t("wbSave")}
              aria-keyshortcuts="Meta+S Control+S"
              disabled={busy}
              onClick={() => {
                void session.flush();
              }}
            >
              <span className="wb-full">{t("wbSave")}</span>
              <span className="wb-short">{t("wbSaveShort")}</span>
            </Button>
            <Button
              variant="primary"
              title={submit}
              aria-label={submit}
              aria-keyshortcuts="Meta+Enter Control+Enter"
              disabled={busy}
              onClick={onSubmit}
            >
              <span className="wb-full">{submit}</span>
              <span className="wb-short">
                {t(personal ? "wbDoneShort" : "wbSubmitShort")}
              </span>
            </Button>
          </>
        )}
      </div>
      <span role="status" className="wb-nav-notice">
        {notice}
      </span>
      {help && (
        <TaskShortcuts
          components={components}
          personal={personal}
          onClose={() => {
            setHelp(false);
          }}
        />
      )}
    </>
  );
}
