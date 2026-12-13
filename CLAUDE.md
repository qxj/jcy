# 仓库约定

这些约定只针对本机这份 fork：https://github.com/qxj/jcy

- 个人改动的集成分支是 `qxj`。不要直接在 `qxj` 上提交。
- 每个新任务新开一个 git worktree，从 `qxj` 拉功能分支。不要在已有工作区里并行改同一份检出。
- 任务做完后及时向 `qxj/jcy` 的 `qxj` 分支提 PR，并合并进远程 `qxj`。
- 不要向上游 `jcymeow/jcy` 提 PR，除非仓库主人明确要求。
- 控制器界面使用 PySide6。不要再引入 Tk。
