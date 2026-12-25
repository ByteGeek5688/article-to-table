# 规格 JSON 与输出格式

## 一、规格 JSON 字段

唯一中间产物。所有输出格式都由它渲染，不要绕过它直接手写表格。

```json
{
  "source": {
    "title": "原文标题（没有就写「原文未提及」）",
    "origin": "URL 或文件路径",
    "paragraph_count": 24,
    "char_count": 5320
  },
  "article_type": "news | product | business | research | data | guide | opinion",
  "tables": [
    {
      "id": "T1",
      "title": "表名，明确说明表的内容",
      "pattern": "timeline | compare | stats | pros-cons | problem-solution | action | concept | people | viewpoint | analysis | generic",
      "purpose": "这张表回答什么问题（一句话）",
      "columns": ["列名1", "列名2", "出处"],
      "rows": [["值", "值", "P3"]],
      "derived_columns": [],
      "notes": "需要用户知道的限定说明；无则填空字符串"
    }
  ],
  "summary": "2–4 句基于原文的小结，不引入原文没有的信息"
}
```

字段约定：
- `id` 用 `T1`、`T2`…，与 `--tables` 参数对应。
- `rows` 每行单元格数量必须等于 `columns` 长度（校验器 E1 会检查）。
- `derived_columns` 登记由计算得到的列名（如同比、合计、换算值）。登记后该列跳过数字校验。**能不算就不算**，优先只保留原文给出的数字。
- `pattern` 为 `analysis` 的表，notes 必须写明「本表为 AI 分析，非原文事实」。
- `summary` 只做归纳，不做评价、不给建议（除非原文给了建议）。

## 二、输出格式

| 格式 | 命令 | 说明 |
|---|---|---|
| Markdown（默认） | `--format md` | 直接输出到对话；单元格内换行转 `<br>`，竖线自动转义 |
| CSV | `--format csv --out x.csv` | UTF-8 BOM，Excel 双击可直接打开不乱码 |
| Excel | `--format xlsx --out x.xlsx` | 每个表一个工作表，另加「说明」工作表（原文信息、表用途、标注约定）；首行冻结、列宽自适应、纯数字写为数值 |
| JSON | `--format json --out x.json` | 保留完整结构，便于二次处理 |

视图参数（可组合）：
- `--tables T1,T3` 只输出指定表
- `--sort-by 列名 --order asc|desc` 按列排序（自动识别数字、日期、重要性高/中/低）
- `--top-n N` 每张表只保留前 N 行
- `--no-summary` / `--no-notes` 去掉小结或表说明

排序与截断必须用参数完成，不要手工重排或删行。

## 三、标注约定（所有格式统一）

| 标注 | 含义 |
|---|---|
| 「原文未提及」 | 原文没有提供该信息 |
| 「待确认」 | 原文表述存在歧义或内部矛盾 |
| 「AI分析」开头 | 非原文事实的模型分析结论 |
| 出处列 P 编号 | 对应 `segment_text.py` 输出的段落编号 |
| 「—」 | 该项对当前行不适用（如某产品没有该功能维度） |

## 四、交付模板

```
表格（Markdown 直接给出 / 文件用卡片给出）

结构说明：一句话说明选了什么结构、为什么。

校验：ERROR 0；WARN n 条（逐条说明原因）。
提醒：原文未提及的关键字段 / 待确认项 / AI 分析部分的边界。
```

不要复述原文，不要写方法论长文。

## 五、完整示例

原文（节选）：

```
P1  ## 某公司发布新款便携储能电源
P2  2024年3月1日，某公司在深圳发布 X1 便携储能电源，售价 199 美元。
P3  ## 市场表现
P4  上市首月销量达到 12.5 万台，同比增长 35%。
P5  该产品由东莞某工厂代工，官方未公布保修政策。
```

规格 JSON：

```json
{
  "source": {"title": "某公司发布新款便携储能电源", "origin": "示例", "paragraph_count": 5, "char_count": 96},
  "article_type": "product",
  "tables": [
    {
      "id": "T1",
      "title": "X1 便携储能电源核心信息",
      "pattern": "generic",
      "purpose": "汇总产品发布与市场表现的关键事实",
      "columns": ["项目", "内容", "出处"],
      "rows": [
        ["发布时间", "2024年3月1日", "P2"],
        ["发布地点", "深圳", "P2"],
        ["售价", "199 美元", "P2"],
        ["首月销量", "12.5 万台", "P4"],
        ["销量同比", "增长 35%", "P4"],
        ["代工厂", "东莞某工厂", "P5"],
        ["保修政策", "原文未提及", "P5"]
      ],
      "derived_columns": [],
      "notes": "原文明确写「官方未公布保修政策」，故保修政策记为原文未提及"
    }
  ],
  "summary": "X1 于 2024年3月1日在深圳发布，售价 199 美元，上市首月销量 12.5 万台、同比增长 35%，由东莞某工厂代工。"
}
```

校验命令：

```bash
python3 scripts/validate_table.py spec.json --source article.txt
```

渲染命令：

```bash
python3 scripts/build_table.py spec.json --format md
python3 scripts/build_table.py spec.json --format xlsx --out x1.xlsx
```
