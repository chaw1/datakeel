import type { evidenceSlicesEn } from "./evidenceSlicesEn";

export const evidenceSlicesZh: Record<keyof typeof evidenceSlicesEn, string> = {
  evSlicesTitle: "已保存的切片",
  evSlicesLive: "此浏览器只保存筛选条件。保存的查询读取当前实时数据。",
  evSlicesSelect: "已保存的切片名称",
  evSlicesSaveCurrent: "保存当前查询",
  evSlicesLoad: "加载切片",
  evSlicesRename: "重命名",
  evSlicesDelete: "删除",
  evSlicesExport: "导出 JSON",
  evSlicesImport: "导入 JSON",
  evSlicesName: "切片名称",
  evSlicesJson: "切片 JSON",
  evSlicesSave: "保存切片",
  evSlicesSaveName: "保存名称",
  evSlicesAdd: "导入切片",
  evSlicesCancel: "取消",
  evSlicesDone: "完成",
  evSlicesConfirmDelete: "删除切片",
  evSlicesDeletePrompt: "删除这个已保存的切片？",
  evSlicesConfirmReset: "清除损坏的切片",
  evSlicesResetPrompt: "清除此数据集在当前浏览器中保存的所有切片？",
  evSlicesPaste: "粘贴从当前数据集导出的单个切片配方。",
  evSlicesCopy: "复制这段 JSON 即可分享保存的筛选条件。",
  evSlicesRetry: "重试读取本地存储",
  evSlicesSaved: "切片已保存。",
  evSlicesRenamed: "切片已重命名。",
  evSlicesDeleted: "切片已删除。",
  evSlicesLoaded: "已加载切片，正在读取当前数据。",
  evSlicesImported: "切片已导入，选择“加载切片”即可查询。",
  evSlicesReset: "已清除此数据集损坏的切片。",
  evSlicesError: "切片操作失败",
  evSlicesError_invalidJson: "请检查 JSON 语法，或重新粘贴导出的切片配方。",
  evSlicesError_invalidFormat:
    "请使用完整的单个切片配方，补齐必填字段并移除多余字段。",
  evSlicesError_invalidVersion: "当前不支持这个格式版本，请导入版本 1 的切片。",
  evSlicesError_wrongDataset:
    "该切片属于其他数据集，请切换到对应数据集后再导入。",
  evSlicesError_invalidName: "请输入非空白名称，最多 {maxName} 个字符。",
  evSlicesError_invalidFilters: "请对照新导出的切片，检查筛选字段及其取值。",
  evSlicesError_invalidRange:
    "质量分应在 0 到 100 之间，且最低分不能超过最高分。",
  evSlicesError_tooLarge: "请使用不超过 {maxKiB} KiB 的切片配方。",
  evSlicesError_duplicateName: "已有同名切片，请换一个名称。",
  evSlicesError_limitReached:
    "此数据集已达到 {maxCount} 个切片上限，请删除一个后再试。",
  evSlicesError_sliceChanged:
    "另一个标签页已更改此切片，请从更新后的列表中重新选择。",
  evSlicesError_missingSlice: "此切片已被移除，请从更新后的列表中重新选择。",
  evSlicesError_storageCorrupt:
    "无法读取此数据集的已保存切片，请重试或清除损坏的切片。",
  evSlicesError_storageDenied:
    "浏览器阻止了切片存储，请允许此网站使用本地存储后重试。",
  evSlicesError_storageFull:
    "浏览器存储已满，请为此网站腾出空间后重试。也可以前往其他数据集，先导出再删除切片。",
};
