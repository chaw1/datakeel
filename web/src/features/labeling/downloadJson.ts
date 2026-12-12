import type {
  AnnotationRecord,
  RevisionCandidates,
} from "../../api/production";

/** Download a local copy and release the object URL after the click is dispatched. */
export function downloadJson(
  value: AnnotationRecord | RevisionCandidates,
  filename: string,
) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 0);
}
