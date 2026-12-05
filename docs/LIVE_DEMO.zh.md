# 容器分发（GHCR）与只读在线演示部署

[English](LIVE_DEMO.md) · [小团队部署指南](DEPLOYMENT.zh.md) · [离线演示导览](DEMO.md)

本指南说明如何拉取官方多架构 GHCR 容器镜像，以及如何在单台云主机上托管一个零 API Key、
只读隔离、定时自动重置的公开 Live Demo 实例。

## 1. 官方多架构容器镜像（GHCR）

维护者通过手动工作流 [`.github/workflows/publish-ghcr.yml`](../.github/workflows/publish-ghcr.yml)
发布 `linux/amd64` 与 `linux/arm64` 双架构镜像。流水线依次执行 `make check-public`、
前端产物哈希核验、`make build-wheel`（生成带完整 SHA-256 哈希锁的 wheel 与依赖清单），
推送 `ghcr.io/chaw1/datakeel:<version>` 与 `:latest`，并附加 GitHub 构建溯源证明（Build Provenance Attestation）。

使用 Docker 一条命令在本机启动离线演示：

```bash
docker run --rm -p 127.0.0.1:8765:8765 ghcr.io/chaw1/datakeel:latest demo --host 0.0.0.0
```

随后打开 `http://127.0.0.1:8765`，全程无需模型 API Key 或外部数据库。部署前可验证镜像构建溯源签名：

```bash
gh attestation verify oci://ghcr.io/chaw1/datakeel:latest --owner chaw1
```

## 2. 托管只读公开 Live Demo

根目录提供的 [`compose.demo.yaml`](../compose.demo.yaml) 用于启动强隔离的单容器演示栈：

- **仅回环监听：** 端口严格绑定在 `127.0.0.1:8765:8765`，不直接暴露公网。
- **内存临时 SQLite：** 数据目录 `/data` 挂载在 `tmpfs`（上限 512 MiB），容器启用只读根文件系统
  （`read_only: true`）、剥离全部 Linux capabilities（`cap_drop: [ALL]`）、禁止提权
  （`no-new-privileges:true`）以及 1 CPU / 1 GiB 内存硬限。
- **零外部凭证：** 不注入任何大模型 API Key、对象存储密钥或数据库密码。

在宿主机启动演示容器：

```bash
docker compose -f compose.demo.yaml up -d
```

### 只读反向代理（Caddy）

在 `127.0.0.1:8765` 前部署 Caddy，负责 HTTPS 证书、强制覆写客户端伪造的 `X-Datakeel-Actor`
请求头，并在代理层拦截所有非只读 HTTP 方法：

```caddyfile
demo.datakeel.example.org {
    @blocked_write {
        not method GET HEAD OPTIONS
    }
    respond @blocked_write "只读在线演示环境 — 如需体验完整写入与审批流，请在本机运行 uvx datakeel demo" 403

    header {
        X-Content-Type-Options "nosniff"
        X-Frame-Options "DENY"
        Referrer-Policy "strict-origin-when-cross-origin"
    }

    reverse_proxy 127.0.0.1:8765 {
        header_up X-Datakeel-Actor "public-demo-viewer"
    }
}
```

### 定时干净重置

由于 `/data` 运行在内存 `tmpfs` 上，只需按小时重启容器即可无残留恢复初始演示状态（cron 或 systemd timer）：

```bash
0 * * * * docker compose -f /opt/datakeel/compose.demo.yaml restart demo >/dev/null 2>&1
```

### 公开上线前核验清单

1. `curl -i https://demo.datakeel.example.org/api/datasets` 返回 `200` 与离线演示数据集。
2. `curl -i -X POST https://demo.datakeel.example.org/api/datasets` 被 Caddy 直接拦截并返回 `403`。
3. `curl -i -H "X-Datakeel-Actor: local" -X POST https://demo.datakeel.example.org/api/actions/plans` 返回 `403`。
4. 公网无法直连宿主机的 `8765` 端口（仅限 `127.0.0.1` 回环访问）。
