# PALE Snapshot｜中文说明

面向 Markdown 与 Obsidian 用户的独立 Git 快照工具。只读取工作文件，在另一个私有目录保存历史。当前为 0.2.0 开发预览版，不能作为唯一备份。0.1.0 曾通过真实 Mac 和 GitHub 合成数据恢复验证；新版仍需重新验收。

## 安装

macOS：在源码目录执行 `bash install.command`，选择实际工作文件夹并确认。不安装插件、不修改笔记、不上传云端。已有同名配置只提供刷新定时任务，不覆盖。安装器还会创建 `~/.local/bin/pale-snapshot`，不会修改 shell 配置。`bash uninstall.command` 停止定时任务并移除匹配的默认启动器，保留数据与配置。

`python3 snapshot.py status` 查看状态；确认 `last_agent_success` 与 `agent_version` 才能判断新版后台实际执行成功。睡眠、关机、权限、云盘占位文件都可能影响备份。

默认数据目录：`~/Library/Application Support/PALE Snapshot/default/`，与公开代码仓库分开。通过 `--state` 指定独立项目目录，参数在子命令前。

## 常用命令

```sh
python3 snapshot.py snapshot --message '大规模改稿前'
python3 snapshot.py history
python3 snapshot.py mark first-draft
python3 snapshot.py restore first-draft --to "$HOME/Recovered-Notes"
python3 snapshot.py restore first-draft --file 'Chapter.md' --to "$HOME/Recovered-Chapter"
python3 snapshot.py diff first-draft --file 'Chapter.md'
python3 snapshot.py doctor
python3 snapshot.py verify
python3 snapshot.py pause
python3 snapshot.py schedule
```

恢复到不存在的新目录，原稿不变。选定文件全部写完并逐个校验后，目标目录才会出现。如果同名文件、目录或链接已经存在，或者恢复时被其他程序抢先创建，工具不会覆盖它。强制结束进程可能留下隐藏的临时目录，但那不是恢复结果。先检查再选择复制回工作目录。`verify` 不代替真实恢复演练。移动原目录后使用 `rebind 新路径 --confirm`。

## 异地备份

公开源码仓库和私有笔记仓库不能混用。可选 GitHub CLI：`gh auth login --hostname github.com`，创建空的私有数据仓库 `gh repo create my-notes-history --private`，再用 `python3 snapshot.py remote-enable OWNER/my-notes-history --confirm-upload` 授权上传全部历史。替换 OWNER。

每次推送前检查私有性和唯一 ID，但不能防止后来改变可见性或账号被盗。私有仓库不是端到端加密。敏感内容应使用独立加密备份。`remote-disable` 只停止未来上传。新版保留上次登记的远端 ID，允许安全重连同一私有仓库（远端 main 必须是本地 main 的祖先，且只有这一个远端分支）；旧版已关闭的远端不具备此记录，需要另建空私有仓库。

## Obsidian

保留唯一工作目录，无需插件。不修改 Vault 同步或附件设置。默认排除 `.obsidian`、`.git`、`.trash`、`.DS_Store` 和 `._*`；仅备份所选目录内的普通文件。外部附件、空文件夹、完整 macOS 元数据及插件配置不在范围内。另用 Time Machine 保护整个 Vault、本地历史和系统配置。

## 故障与验证

`doctor` 检查源目录、Git 历史、快照新鲜度、后台安装与运行版本；`doctor --network` 额外检查远端身份。连续三次后台失败尝试通知，每类每天至多一次；后台完全无法启动时无法自我通知，应检查状态。正常后台日志限 256 KiB；启动错误另存 `agent-startup.log`，需要人工检查。若历史库缺失或回退，程序拒绝重新初始化。单文件恢复始终输出到新目录，不覆盖笔记。

新版实机验收：`bash scripts/validate-mac.sh`（仅使用合成文件）。见 [验收流程](validation.md)。
