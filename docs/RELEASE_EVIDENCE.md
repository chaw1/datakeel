# 离线发布取证与训练内容透明摘要草案

发件人可以为已导出的 release 签发独立取证目录。收件人凭自己持有的信任策略和预期 release ID，在本机核对签名、文件、六项交付检查和摘要来源。检查通过的包仍可能缺少训练时段或授权材料。此时退出码为零，草案状态为 `draft_with_gaps`，并列出逐项缺口。

交付目录或 tar 的导出方法见 [Dataset comparison and delivery](RELEASES.md#export-and-verify-independently)。本页两个命令在安装好的 Datakeel 环境中运行，无需数据库、API、模型、时间戳服务或网络。取证实现使用现有运行时闭包中已锁定的 `cryptography==50.0.2`。新增直接依赖会改变锁文件的根包元数据，本功能沿用已有锁和许可记录。

## 本机跑通一个生成样例

以下命令从仓库根目录执行，假设锁定依赖已经安装。第一步在临时目录生成一份单文件 release、一份提供者声明和一对一次性 Ed25519 密钥。真实交付使用独立保管的签名密钥。收件人应从已认证的独立渠道取得公钥和预期身份。示例在一台机器上用两个目录演示这一交接。

```sh
umask 077
export EVIDENCE_DEMO="$(mktemp -d)"
uv run --offline --locked python - <<'PY'
import hashlib
import json
import os
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from datakeel.core.delivery_models import (
    DeliveryFile, DeliveryLineage, DeliveryManifest, DeliveryRecord, DeliveryRecords,
)
from datakeel.delivery.manifest import manifest_hash

base = Path(os.environ["EVIDENCE_DEMO"])
package = base / "package"
(package / "files").mkdir(parents=True)
sender = base / "sender"
recipient = base / "recipient"
sender.mkdir()
recipient.mkdir()

data = b"Generated training example\n"
name = "files/example.txt"
(package / name).write_bytes(data)
identity = {"dataset_id": "demo-dataset", "version_id": "version-1", "release_id": "release-1"}
record = DeliveryRecord(path=name, source_version="version-1", lineage_refs=("version-1",),
                        annotation_count=0, label_count=0)
item = DeliveryFile(**record.model_dump(), size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                    media_type="text/plain")
manifest = DeliveryManifest(release_id="release-1", dataset_id="demo-dataset", tag="v1.0.0",
                            source_version="version-1", files=(item,), file_count=1,
                            total_bytes=len(data), manifest_sha256="0" * 64,
                            lineage=(DeliveryLineage(version_id="version-1", dataset_id="demo-dataset"),))
manifest = manifest.model_copy(update={"manifest_sha256": manifest_hash(manifest)})
(package / "MANIFEST.json").write_text(manifest.model_dump_json(), encoding="utf-8")
(package / "RECORDS.json").write_text(DeliveryRecords(files=(record,)).model_dump_json(), encoding="utf-8")
claims = [{"field": "provider_name", "value": "Example Provider"},
          {"field": "model_name", "value": "Example Model"},
          {"field": "training_stage", "value": "Pretraining"}]
(sender / "declaration.json").write_text(json.dumps({**identity, "claims": claims}), encoding="utf-8")
key = Ed25519PrivateKey.generate()
(sender / "signer.pem").write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
(recipient / "publisher.pub").write_bytes(key.public_key().public_bytes_raw())
PY

uv run --offline --locked python -m datakeel.cli.release_evidence "$EVIDENCE_DEMO/package" \
  --output "$EVIDENCE_DEMO/evidence" --private-key "$EVIDENCE_DEMO/sender/signer.pem" \
  --declaration "$EVIDENCE_DEMO/sender/declaration.json" --frozen-at 2026-07-15T10:00:00Z
```

收件人用预先取得的 32 字节原始公钥制作信任策略。生产中，策略版本、有效期、发布者名称、可接受的 dataset/version 和公开地址由收件人决定。请将策略文件和签发私钥都保存在交付包、取证目录之外。

```sh
uv run --offline --locked python - <<'PY'
import base64
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

recipient = Path(os.environ["EVIDENCE_DEMO"]) / "recipient"
raw = (recipient / "publisher.pub").read_bytes()
now = datetime.now(UTC)
policy = {
    "version": "demo-policy-1", "dataset_id": "demo-dataset", "version_id": "version-1",
    "valid_from": (now - timedelta(minutes=1)).isoformat(),
    "valid_until": (now + timedelta(days=1)).isoformat(),
    "signers": [{"publisher": "Example Release Team", "keyid": hashlib.sha256(raw).hexdigest(),
                 "public_key": base64.b64encode(raw).decode("ascii")}],
    "approved_public_urls": [],
}
(recipient / "trust.json").write_text(json.dumps(policy), encoding="utf-8")
PY

uv run --offline --locked datakeel reconcile "$EVIDENCE_DEMO/package" \
  --attestation "$EVIDENCE_DEMO/evidence" --trust "$EVIDENCE_DEMO/recipient/trust.json" \
  --expect-release release-1 --expect-dataset demo-dataset --expect-version version-1 --json
```

示例的 `passed` 为 `true`，`reconciliation.categories` 含六个通过项。签名收据包含 `signature_verified`、`trusted_publisher`、`subjects_verified`、密钥指纹和策略有效期。打开 `evidence/public-draft.json` 可见 `training_window`、`source_authorization` 等缺项、原因和稳定的 `fact_id`。这些 ID 可以回查内部索引。

## 为已有交付包签发材料

| 输入 | 接受的事实 |
| --- | --- |
| `PACKAGE` | release 目录、未压缩 tar 或 gzip tar，根目录含原始 `MANIFEST.json`、`RECORDS.json` 和登记的数据文件 |
| `--output SIDE` | 新建的包外目录。请选用操作者控制的已有父目录，目标须未被占用 |
| `--private-key PATH`、`--frozen-at INSTANT` | Ed25519 PKCS#8 无口令 PEM 文件与显式带时区时间。运行时读取密钥文件，签名不含私钥 |
| `--parent-sha256 HEX` | 提供者显式指定的父版本摘要，64 位小写十六进制。缺省为 `null` |
| `--datasheet FILE` | Datakeel `DatasheetDocument` JSON，含已保存的 ID、时间及与交付一致的 dataset/version。按原事实 ID 引用值与文件摘要。[Datasheets](DATASHEETS.md) |
| `--croissant FILE` | 冻结的 Datakeel Croissant 1.1 JSON。验证逻辑 dataset ID、`version` 及完整 FileObject 摘要和字节数的多重集。导出时应固定实际不可变版本和安全的公开 HTTPS 基址或相对逻辑引用。使用本机默认服务地址生成的文档须重新冻结，随后保留该次导出的原始字节 |
| `--declaration FILE` | 面向特定 release、dataset、version 的提供者声明。字段缺失会进入草案缺口 |
| `--attachment NAME=FILE` | 可重复，文件按独立逻辑名称登记和流式取摘要。名称以 ASCII 字母或数字起始，后续可用字母、数字、点、下划线或连字符，结尾不能用点。总长至多 96 个字符 |
| `--review-evidence NAME`、`--publication-evidence NAME` | 分别引用已登记的审核、发布授权附件。两种附件与签名者指纹独立记录 |
| `--allow-public-url URL` | 可重复，每项为获准公开的完整规范 HTTPS 地址。收件人信任策略的 `approved_public_urls` 还须覆盖签名载荷所列的每个地址 |

`--output` 与交付包应位于互不包含的路径。创建时先完成安全快照和六项核验，在同一文件系统的临时目录内构建全部文件，成功后才把整个目录重命名到目标位置。任一步报错均返回非零。

## 公开字段和缺口

提供者声明顶层包含 `release_id`、`dataset_id`、`version_id`、`claims`，以及有适用网络采集时的 `crawl_inventory`。每条 claim 有一个 `field` 和字符串 `value`，可附 `attachment` 逻辑名。每个字段只能声明一次。公开字段请使用已审核可发布的文字。字段和值均受校验，公开地址只从专门的地址字段和批准清单进入草案。

| 部分 | 支持的声明字段 |
| --- | --- |
| 提供者与使用情况 | `provider_name`、`model_name`、`model_version`、`training_stage`、`training_window`、`training_use`、`training_scale_by_modality`、`update_reason` |
| 数据来源 | `public_datasets`、`private_datasets`、`web_collection`、`user_data`、`synthetic_data`、`synthetic_use`、`other_sources`、`source_authorization`、可选 `public_source_url` |
| 适用的网页采集详情 | `crawler_names`、`collection_window` 和按采集体积计算的 `web_top_domains` |
| 处理措施 | `processing`、`rights_reservations`、`illegal_content_measures` |

- **measured** 标注在快照中实际读取或计算的值。公开部分包括 release 文件总数、字节和按模态统计的文件数。提供者须另外交代模型实际采用的子集、用途、模态规模和单位。内部索引同时记录 RECORDS 的文件数、标注数和标签数，以及 Croissant 分发清单的核对结果。
- **declared** 标注提供者显式填报的模型、用途、窗口及来源。说明书中的既有陈述仅进入内部索引，并保留原始事实 ID、来源和记录时间。训练窗口和采集窗口都用 `YYYY-MM-DD to YYYY-MM-DD`。`synthetic_use` 用 `none`、`training`、`cleaning_only` 或 `training_and_cleaning`。授权、处理、权利保留和非法内容排除声明须引用证据附件。签名固定声明及附件的字节，授权范围和执行效果仍由提供者复核。
- **missing** 连同稳定 ID 和原因标出缺少的适用字段或支持文件。模型所用的具体 release 及训练时间、授权或执行范围无法从交付文件数推算。缺口产生 `draft_with_gaps`。所需材料齐备时的 `draft_for_review` 表示可以交由提供者审阅。

有网页采集时，提供者可随声明提交 `crawl_inventory`，例如 `{"total_domains":1,"sme":false,"domains":[{"domain":"example.org","collected_bytes":200}]}`。只有声明的完整域名总数与逐域记录齐备时才可推导排行。按采集字节数降序，同量按域名排序。一般列前 10%，SME 列前 5% 和 1,000 个中较小的一项，实现对分数个域名向上取整。待公开的各域名须分别批准其 HTTPS origin，例如 `https://example.org`。明确声明 `web_collection` 为 `none` 时，采集器、采集窗口与排行榜免填。公共链接要求精确匹配批准值，排除 IP、私域后缀、凭证、端口、查询串和片段。验证器还检查 Croissant 中的来源、下载位置等结构化链接。私密或不安全的地址会令输入校验失败。词表与 JSON-LD context 只作本地数据读取，工具不访问链接。[Commission Q&A](https://digital-strategy.ec.europa.eu/en/faqs/template-general-purpose-ai-model-providers-summarise-their-training-content)

## 收件、审核与留存

| 文件 | 如何核对和使用 |
| --- | --- |
| `envelope.json` | 单签名 DSSE 信封。`payloadType` 为 `application/vnd.in-toto+json`。按 DSSE PAE 对类型与解码后的原始载荷字节验签，验签后解释同一份字节 |
| `internal-index.json` | 签名 subject。每项有稳定 ID、来源、状态、取值和可用的证据摘要。可追溯已声明的附件及缺项原因，供内部审阅 |
| `public-draft.json` | 独立签名 subject。仅投影公开字段、有限计数、事实 ID、对应证据摘要、状态及受控的缺口原因。仅此文件供提供者进行公开前审核 |
| `declaration.json`、`datasheet.json`、`croissant.json`、`attachment.NAME` | 可选内部原件。每个文件的原始字节列入签名 subject，可用于重新生成和比对两个视图。内部字段、附件原文、原始 URL 和标识可能包含私密材料 |

in-toto Statement v1 的每项 `subject[].digest.sha256` 直接绑定命名文件原始字节，包括包内 `MANIFEST.json`、`RECORDS.json`。文件载荷通过 MANIFEST 内登记的摘要和六项核验绑定。应分别留存 release 平台快照摘要、MANIFEST 内排除自身字段后的规范 JSON 摘要，以及本次签名所用的 MANIFEST 原始字节摘要。predicate URI 为 `https://datakeel.jiawis.com/attestations/release-evidence/v1`，记录三重身份、操作者指定的冻结时间、可选父摘要、审核/发布附件引用、公开地址、算法和签名者指纹。保持输入文件、密钥和冻结时间一致即可复现相同的载荷。旧六项收据的随机 ID 和核验时间只出现在收件结果中。[in-toto Statement v1](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md) · [DSSE protocol](https://github.com/dsse-lf/dsse/blob/master/protocol.md)

信任文件可登记多个发布者，用 `keyid` 缩小候选范围后检查外部公钥的 SHA-256 指纹并用公钥验签。收件时的本机时间必须位于 `[valid_from, valid_until)`。收据记录策略版本、有效期和 `offline-trust-list-only`。撤销或轮换由收件人独立更新本地信任表。操作者提供的冻结时间属于发布声明，不能证明独立授时。收件端同时比较预期 release ID、策略规定的 dataset/version 和实际包内身份。`--expect-dataset` 和 `--expect-version` 可进一步限定身份。

`--attestation` 模式使用包内 MANIFEST。JSON 将原六项结果放在 `reconciliation`，将收件人信任表内的签名者身份及各项比对结果放在 `attestation`，并报告 `draft_status` 或 `error`。签名通过后，`identity_verified`、`disclosure_policy_verified`、`subjects_verified` 分别报告身份、公开来源范围和文件摘要的比对结果。有一项失败也保留其他项的观测结果。核验通过返回 0，内容、签名或策略核验失败返回非零。只用 `datakeel reconcile PACKAGE --json` 仍返回原来的六项报告。额外文件放进交付包会破坏库存检查。取证目录也校验精确库存、所有命名文件的摘要和重新投影的文档。

## 输入边界和资源预算

- 包快照限制为 20,000 个对象（含隐式父目录）、总展开字节 8 GiB，MANIFEST 和 RECORDS 各至多 16 MiB。单个路径最多 32 层，每个分量最多 255 个 UTF-8 字节。拒绝路径逃逸、别名、重复、冲突、特殊设备、符号链接和硬链接。
- 创建和验签需要支持 POSIX 文件描述符的环境，例如 macOS 或 Linux。目录读取固定文件身份并检测并发修改。tar 支持普通文件和目录，接受受限的本地 PAX 属性，单个扩展头至多 16 KiB。成员和展开预算均在取摘要前核对。数据分块复制到私有临时目录，对账与取摘要共用同一快照。
- 提供者 JSON、datasheet、Croissant、信任策略、签名信封、索引及草案各至多 4 MiB。每份声明最多 1,000 条 claims，取证索引最多 1,000 个事实。附件最多 128 个，每个至多 512 MiB。侧件总预算为 1 GiB，创建时为必需与可选 JSON 预留空间。临时磁盘需容纳解包后的 release 与取证文件。
- 256 MiB 单文件目录夹具使用独立空运行作 RSS 基线。一次完整签发和独立验签实测从 214,810,624 B 到 222,691,328 B，增加 7,880,704 B（7.52 MiB）。测试要求增量低于 64 MiB。JSON、文件数和平台会影响其他输入的峰值。

## 模板来源和适用范围

Article 53(1)(d) 面向将通用人工智能模型投放欧盟市场的提供者。提供者负责汇总实际训练使用的内容、核实所有适用栏目、审阅和发布。单个数据集 release 只覆盖其登记的交付材料。进一步训练引起摘要变化时，按官方说明每六个月更新一次，重大变化应更早更新。Article 53(1)(c) 的版权政策另行维护。此工具输出草案，不签发法律合规判断、ISO 认证或 SLSA 等级。[EU AI Act](https://eur-lex.europa.eu/eli/reg/2024/1689/oj/eng) · [Commission template and explanatory notice](https://digital-strategy.ec.europa.eu/en/library/explanatory-notice-and-template-public-summary-training-content-general-purpose-ai-models) · [Commission Q&A](https://digital-strategy.ec.europa.eu/en/faqs/template-general-purpose-ai-model-providers-summarise-their-training-content)

草案固定引用 2025-07-24 英文模板，记录两个原件的身份。说明 PDF 为 321,595 B，SHA-256 为 `be6cdf10131c3fd9eb9265e592b23609fd7df2d2c9692517017f739188d408be`。可填写文件为 70,622 B，SHA-256 为 `ec803008a5263a485146b24497a3445e2ea32f8b73f818e67652ad70de40f09b`。正文与标准原件由发布机构维护。[English notice](https://ec.europa.eu/newsroom/dae/redirection/document/118480) · [English form](https://ec.europa.eu/newsroom/dae/redirection/document/118578) · [Croissant 1.1](https://docs.mlcommons.org/croissant/docs/croissant-spec-1.1.html)
