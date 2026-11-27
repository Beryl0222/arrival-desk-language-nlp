# 首站服务台的双语代办与转介

模拟口岸的中英文留言、窗口说明及回执交接记录。办理条件仅适用于这套演练材料。

## 资料

`materials/` 保存本地合成资料，每行是一个 UTF-8 JSON 对象。业务记录编号只在所在文件中唯一。各来源文书保持原有措辞，便于按原文定位。

中央中文和英文的同一说明可由 parent 及同版 edition 对照。供应这些文件的窗口可能自行说明服务范围。留言中的姓名和个人情况仅供本地演练。

### windows.jsonl

字段为 `id`、`name`、`name_en`、`info`。窗口代码、名称和交接所需的信息类型。info 范围面向该窗口，不代表申请人必然满足条件。

### guides.jsonl

字段为 `id`、`topic`、`authority`、`window`、`language`、`issue`、`edition`、`parent`、`text`。authority 的 central 表示共同确认的底稿，desk 表示窗口所发的本地说明。issue 为可用时点。同一文件系列的更正以 parent 关联，正文决定更改范围。

### requests.jsonl

字段为 `id`、`time`、`language`、`text`。旅客留言原文，语言字段仅指回执所用语言。

### handoffs.jsonl

字段为 `id`、`request`、`time`、`state`、`source`、`note`。值班簿记录当时采用的材料和回执处理进度。draft 为未送，sent 为已交付。

## 资料核对

运行环境使用 Python 3.11.2 和标准库。进入项目目录运行以下命令，读取全部交接文件并核对字段、记录编号和资料引用。

```sh
python3 -m unittest discover -s tests -v
```
