# 用外部令牌发现和读取 MCP 证据

每个 HTTP 请求携带自己的 Bearer JWT。网关验证签名和受众，把 `(iss, sub)` 映射为 Datakeel 中当前启用的 operator，再以该身份检查证据的查询授权。两个用户可以使用同名客户端和同一条证据链接，各自得到符合本人授权的结果。撤销数据授权后，下一次回读立即重新判定。

## 配置信任并启动

准备一个已初始化的 Datakeel 数据库、已注册的 operator，以及部署方授权服务器提供的 RSA **公钥**和对应的 `kid`。下面的命令生成本地 JSON 配置。请把两个服务地址、subject、operator、key ID 和公钥文件路径换成部署值。

```bash
export DATAKEEL_MCP_PROTECTED_CONFIG="$HOME/.config/datakeel/evidence-gateway.json"
python3 - /path/to/issuer-public.pem "$DATAKEEL_MCP_PROTECTED_CONFIG" <<'PY'
import json
import sys
from pathlib import Path

issuer = "https://identity.example/tenant"
config = {
    "authorization_server": issuer,
    "issuer": issuer,
    "audience": "https://evidence.example/review/mcp",
    "algorithm": "RS256",
    "public_keys": [{"kid": "review-key-1", "pem": Path(sys.argv[1]).read_text()}],
    "subjects": [{"issuer": issuer, "subject": "reviewer-42", "operator": "evidence-reader"}],
    "required_scopes": ["evidence:read"],
    "max_token_bytes": 16384,
}
path = Path(sys.argv[2])
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(config, indent=2) + "\n")
PY

uv run datakeel mcp --transport streamable-http --profile protected-evidence \
  --host 127.0.0.1 --port 8766
```

示例服务在回环地址的 `/review/mcp` 监听。对外提供 HTTPS 的反向代理需要转发该路径和授权头，并保留外部 Host 和协议。代理的请求头限额须容纳令牌、`Bearer ` 前缀及其他 HTTP 头。可追加 `--dataset DATASET_ID` 将整个实例限定在一个数据集。

| 配置 | 约束 |
| --- | --- |
| `authorization_server`、`issuer` | 前者是元数据公布的授权服务器标识，后者必须与 JWT 的 `iss` 精确相同。服务地址使用规范 HTTPS URL，本机回环也支持 HTTP。 |
| `audience` | 固定的 MCP 服务 URI，含实际挂载路径。令牌的 `aud` 可以是该字符串或只含该值的数组。客户端向授权服务器申请令牌时使用这个 URI 作为 `resource`。[RFC 8707](https://www.rfc-editor.org/rfc/rfc8707) |
| `algorithm`、`public_keys` | 本模式固定使用 RS256。每个唯一 `kid` 对应一份至少 2048 位的 RSA 公钥 PEM。所有密钥在启动时解析。 |
| `subjects` | 每条映射包含 `issuer`、`subject` 和 `operator`。每次验签后查询当前注册状态。`local` 和 `local-user` 保留给本地入口。 |
| `required_scopes` | 非空列表。令牌的 `scope` 必须包含全部配置项，以空格分隔。额外 scope 不扩大网关能力。 |
| `max_token_bytes` | 默认 16,384，可调低。超过上限的 Bearer 值在解析签名前即被拒绝。 |

配置只在启动时读取。轮换密钥时，先将新公钥以新 `kid` 加入列表并重启所有网关，再切换签发端。旧令牌过期后删除旧公钥并重启。紧急撤信时，删除对应公钥并重启即可停止接受它签发的令牌。数据授权的撤销和账号停用都直接读取数据库，立即生效。

设置配置路径后，CLI 默认选择 `protected-evidence`。同时选择 stdio、legacy SSE 或任一本地工具 profile 会在监听前报错。显式指定 `--profile protected-evidence` 时，缺少配置、文件不可读或配置无效也会阻止启动。本地 stdio、SSE 和 Streamable HTTP 的原启动方式见[原网关文档](MCP.md)。

## 客户端调用与错误处理

1. 客户端连接配置中的 MCP URI，向每个协议请求添加 `Authorization: Bearer <access-token>`。授权服务器负责登录和签发。网关只持有本地公钥，请求处理期间不访问 IdP。
2. `tools/list` 返回 `find_evidence_refs`。调用时提供已知的 `dataset_id`，单数据集网关可省略。工具的每张卡片都包含资源链接，`resources/templates/list` 也会返回唯一的证据模板。
3. 将返回的 URI 原样传给 `resources/read`。数据库按映射的 operator 校验数据集、原始版本、样本以及详情涉及的关联来源。只有全部通过才返回详情。卡片格式与分页见[证据链接说明](MCP_EVIDENCE_REFS.md)。

| 收到的结果 | 含义 |
| --- | --- |
| HTTP 401 | 请求缺少有效令牌，或主体未映射、账号不存在或已停用。签名、`kid`、`iss`、`aud`、必须存在的 `exp`、可选的 `nbf` 和大小限额均在协议处理之前检查。 |
| HTTP 403，`insufficient_scope` | 身份验证通过，令牌缺少服务配置所需的 scope。 |
| MCP 工具错误或资源错误 | 例如已撤权、错误数据集、版本不匹配、无权读取关联来源，或调用未开放的能力。客户端应停止使用该链接或重新发现。 |

401 的 `WWW-Authenticate` 头包含 `resource_metadata`。示例的公开发现地址为 `https://evidence.example/.well-known/oauth-protected-resource/review/mcp`。其 `resource`、`authorization_servers` 和 `scopes_supported` 来自本地配置。Host、转发头、客户端名称和工具参数均不能更改受众或 operator。[RFC 9728](https://www.rfc-editor.org/rfc/rfc9728)

业务目录只注册一个工具和一个版本化资源模板。数据集目录、记忆、计划、写操作和 prompt 均不开放。受保护入口使用无状态 Streamable HTTP，协议级初始化、列举与读取由锁定的 FastMCP 提供。已通过身份验证的目录查询、发现、读取及相关拒绝写入现有调用审计，记录映射后的 operator、操作、摘要和结果。令牌及完整 claims 不进入业务调用、审计、错误或跟踪。

## 本机验证

测试使用运行时生成的两把 RSA 密钥、两个注册账号和隔离的 SQLite。两个客户端使用相同名称，读取同一个受限样本。数据库也向 `local` 授予该样本的读取权限，因此误用本地身份会直接暴露在测试结果中。

| 2026-11-28，Apple M5 Pro，SQLite，回环 HTTP | 实测 |
| --- | ---: |
| 连续读取（100 组，每组 10 个在途请求） | 1,000 |
| 有权账号读成功 / 无权账号被拒 | 500 / 500 |
| 结果或数据库审计归属串用 | 0 |
| 外部 IdP 调用 | 0 |
| 每请求额外身份校验 P50 / P95 | 2.053 ms / 3.226 ms |

计时包围服务端单次 `verify_token`，包括签名、claims、映射、工作线程调度和一次当前账号 SQL 查询。样本排除了握手、证据读取和调用审计的耗时。测试逐条核对响应和按 operator 分组的审计计数，阻止外部 DNS 和套接字连接。这是该次并发运行的观测值，重跑会随机器负载变化。

锁定的 FastMCP 4.1.3 与 MCP SDK 2.3.0 在自动模式下协商到 `2026-07-28`，在显式 legacy 协议模式下协商到 `2025-11-25`。两种协议都通过此 HTTP 入口完成发现、回读和撤权验证。上表采用后者。测试还序列化实际 FastMCP spans 为 OTLP，并核对调试日志、协议错误及审计记录中没有原令牌、编码后的 claims 或测试用私密标记。

独立启动公开 CLI 子进程也通过了回环验证。元数据请求返回 200，无令牌的协议请求返回 401，有权账号通过自动协商找到并读取样本，数据库中的列举、查找和回读审计均归属该账号。两个轮换密钥均完成了验证，移除旧密钥后，其签发的令牌返回 401。令牌长度在 16,384 字节时通过，16,385 字节时被拒。

```bash
uv run pytest -q -s tests/mcp/test_protected_evidence_reads.py -k 1000
uv run pytest tests/mcp -q
```

本轮快速门禁包括 MCP 全部 131 项测试、Ruff 检查与格式、严格 Pyright、源码规模、存储边界、公开工作树扫描和 5 条导入合同。验证范围为本地 SDK、HTTP 服务和 SQLite。生产签发端、TLS 代理、GUI 客户端及 PostgreSQL 需在各部署环境中验证。
