import type { EvidenceFilters as Filters } from "./query";
import type { MessageKey } from "../../i18n/en";

const states: [string, MessageKey][] = [
  ["present", "evPresent"],
  ["unknown", "evUnknown"],
  ["absent", "evAbsent"],
];
export const filterFields: {
  key: Exclude<keyof Filters, "qualityMin" | "qualityMax" | "sort">;
  label: MessageKey;
  options: [string, MessageKey][];
}[] = [
  {
    key: "concept",
    label: "evConcept",
    options: [
      ["", "evAny"],
      ["person", "evPerson"],
      ["car", "evCar"],
    ],
  },
  { key: "presence", label: "evPresence", options: states },
  {
    key: "scene",
    label: "evScene",
    options: [
      ["", "evAny"],
      ["night", "evNight"],
      ["rain", "evRain"],
      ["indoor", "evIndoor"],
    ],
  },
  { key: "sceneState", label: "evSceneState", options: states },
  {
    key: "gap",
    label: "evGap",
    options: [
      ["", "evAny"],
      ["missing", "evMissingLabel"],
      ["present", "evGapPresent"],
      ["unknown", "evGapUnknown"],
    ],
  },
  {
    key: "split",
    label: "evSplit",
    options: [
      ["", "evAny"],
      ["train", "evTrain"],
      ["val", "evVal"],
      ["test", "evTest"],
    ],
  },
  {
    key: "near",
    label: "evNear",
    options: [
      ["", "evAny"],
      ["train", "evTrain"],
      ["val", "evVal"],
      ["test", "evTest"],
    ],
  },
];

export function filterOptionLabel(key: keyof Filters, value: string) {
  return filterFields
    .find((field) => field.key === key)
    ?.options.find(([id]) => id === value)?.[1];
}
