# 合成示例的第三方声明

## LabLens

来源：[yang-rz-602/lablens](https://github.com/yang-rz-602/lablens/tree/e3c2248d04b813299926152dfa2dafbb3f7107bf)，固定版本 `e3c2248d04b813299926152dfa2dafbb3f7107bf`，Runze Yang。MIT 许可及独立的医疗用途提示见下方和 `third_party/lablens/LICENSE`。

- `third_party/lablens/render.py` 改编自上游 `evals/render.py`，保留中文字体选择、报告结构和扫描噪点；改为固定列位置、同源字段、合成水印及脱敏页眉。移除随机患者、样本编号和非中文字体回退。
- `third_party/lablens/indicators_biochem.yaml` 是上游 `data/indicators_biochem.yaml` 的十项节选，按本例成年男性选取参考区间并简化为 YAML 的 JSON 子集。保留每项来源，不沿用上游的编码、换算、临床说明或危急阈值。
- 参考区间的依据与代码版权不同。上游列出的中国卫生行业标准包括 WS/T 404.1-2012、WS/T 404.2-2012、WS/T 404.3-2012 及 WS/T 405-2012；本例仅节选其标注为 404.2 的肌酐、404.3 的血脂，以及标注为检验科公示区间等的部分项目。未使用肝功能、血常规或尿常规字典。上述来源为上游标注，非对标准原文的独立核验。尿白蛋白/肌酐比值及 B 型利钠肽为本项目自拟演示区间，不作为诊疗依据。
- 未引入患者资料、真实报告、字体文件或医学影像数据集。人物、机构、病程及测量值均为虚构，仅供课程技术演示，不诊断、不开药、不替代医生判断。

```text
MIT License

Copyright (c) 2026 Runze Yang

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

---

ADDITIONAL NOTICE — 医疗用途提示

本软件为技术演示，不是医疗器械，未取得也不申请任何医疗器械注册。
本软件不用于疾病的诊断、治疗、治愈或预防，输出内容不构成医学建议。
使用者不得将本软件用于临床决策或替代执业医师的判断。
```

## 渲染依赖（不随仓库分发）

- [Pillow](https://github.com/python-pillow/Pillow)（PIL Software License，MIT-CMU 风格）：绘图、字体排版、PNG 编码。
- [Jinja2](https://github.com/pallets/jinja)（BSD-3-Clause）：渲染合成出院小结的固定模板。
