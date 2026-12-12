import { useCallback, useMemo, useState } from "react";

import { useI18n } from "../../../i18n/useI18n";
import { useImageSource } from "../editors/useImageSource";

import type {
  RevisionCandidates,
  TaskWorkbench,
} from "../../../api/production";

interface Props {
  source: RevisionCandidates;
  sample: TaskWorkbench["sample"];
  candidate: RevisionCandidates["pool"]["candidates"][number];
  name: string;
}

/** Only shift the context window at image edges. Never clip the candidate. */
function cropView({ source, sample, candidate }: Omit<Props, "name">) {
  const tile = source.pool.tiles.at(0);
  if (
    !tile ||
    sample.id !== source.sample_id ||
    !sample.media_type.startsWith("image/") ||
    sample.content_url !==
      `/api/production/tasks/${encodeURIComponent(source.task_id)}/content`
  )
    return null;
  const { full_width: fullWidth, full_height: fullHeight } = tile;
  const [x1, y1, x2, y2] = candidate.box;
  if (
    !Number.isSafeInteger(fullWidth) ||
    !Number.isSafeInteger(fullHeight) ||
    (sample.image_width != null && sample.image_width !== fullWidth) ||
    (sample.image_height != null && sample.image_height !== fullHeight) ||
    ![x1, y1, x2, y2].every(Number.isFinite) ||
    x1 < 0 ||
    y1 < 0 ||
    x2 <= x1 ||
    y2 <= y1 ||
    x2 > fullWidth ||
    y2 > fullHeight
  )
    return null;
  const side = Math.max(24, Math.ceil(Math.max(x2 - x1, y2 - y1) * 1.75));
  const width = Math.min(side, fullWidth);
  const height = Math.min(side, fullHeight);
  const x = Math.max(
    0,
    Math.min(fullWidth - width, Math.floor((x1 + x2 - width) / 2)),
  );
  const y = Math.max(
    0,
    Math.min(fullHeight - height, Math.floor((y1 + y2 - height) / 2)),
  );
  const scale = 512 / Math.max(width, height);
  return {
    url: sample.content_url,
    fullWidth,
    fullHeight,
    x,
    y,
    width,
    height,
    canvasWidth: Math.max(1, Math.round(scale * width)),
    canvasHeight: Math.max(1, Math.round(scale * height)),
    box: {
      left: `${String((100 * (x1 - x)) / width)}%`,
      top: `${String((100 * (y1 - y)) / height)}%`,
      width: `${String((100 * (x2 - x1)) / width)}%`,
      height: `${String((100 * (y2 - y1)) / height)}%`,
    },
  };
}

/** One disposable crop per expanded result, independent of the annotation editor. */
export function CandidateCrop({ source, sample, candidate, name }: Props) {
  const { t } = useI18n();
  const view = useMemo(
    () => cropView({ source, sample, candidate }),
    [source, sample, candidate],
  );
  const { image, failed } = useImageSource(view?.url);
  const [showBox, setShowBox] = useState(true);
  const [unavailable, setUnavailable] = useState(false);
  const draw = useCallback(
    (canvas: HTMLCanvasElement | null) => {
      if (!canvas || !view || !image) return;
      const context = canvas.getContext("2d");
      if (!context) {
        setUnavailable(true);
        return;
      }
      context.drawImage(
        image,
        view.x,
        view.y,
        view.width,
        view.height,
        0,
        0,
        canvas.width,
        canvas.height,
      );
    },
    [image, view],
  );

  if (
    !view ||
    failed ||
    unavailable ||
    (image &&
      (image.naturalWidth !== view.fullWidth ||
        image.naturalHeight !== view.fullHeight))
  )
    return (
      <p role="alert" className="error-text">
        {t("wbPoolCropUnavailable")}
      </p>
    );
  if (!image) return <p role="status">{t("loadingData")}</p>;
  return (
    <figure className="wb-pool-crop">
      <div
        className="wb-pool-image"
        style={{ maxWidth: (320 * view.width) / view.height }}
        role="img"
        aria-label={t("wbPoolCropAlt", {
          label: name,
          id: candidate.candidate_id,
          box: candidate.box.join(", "),
        })}
      >
        <canvas
          ref={draw}
          width={view.canvasWidth}
          height={view.canvasHeight}
          aria-hidden="true"
        />
        {showBox && (
          <span className="wb-pool-box" aria-hidden="true" style={view.box} />
        )}
      </div>
      <figcaption>
        <label className="wb-pool-edge">
          <input
            type="checkbox"
            checked={showBox}
            onChange={(event) => {
              setShowBox(event.target.checked);
            }}
          />
          {t("wbPoolShowBox")}
        </label>
      </figcaption>
    </figure>
  );
}
