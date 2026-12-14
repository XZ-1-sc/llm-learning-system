# 大模型应用工程化个性化学习系统

面向大模型应用开发初学者的个性化学习系统。当前支持创建和查询学习者画像、获取学情测验题目、提交答卷并查询诊断结果。画像和诊断结果保存在 PostgreSQL 中。

## 本地启动（Windows PowerShell）

需要 Python 3.10 和运行中的 Docker Desktop。以下命令均在项目根目录执行。

1. 创建虚拟环境并安装依赖。已有 `.venv` 时可跳过第一条。

   ```powershell
   python -m venv .venv
   & .\.venv\Scripts\python.exe -m pip install -r .\backend\requirements.txt
   ```

2. 如果根目录没有 `.env`，将 `.env.example` 复制为 `.env`，填写自己的 `POSTGRES_PASSWORD`。已有 `.env` 时保留原文件。认证需要独立的 `JWT_SECRET`，不要复用数据库密码或模型密钥，也不要将密钥提交到 Git。可以把安全生成的随机密钥保存在本地 `.env`，或在启动后端的 PowerShell 中执行下面一行，仅给当前会话配置临时密钥（重新生成会使旧令牌失效）：

   ```powershell
   $env:JWT_SECRET = & .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

3. 启动数据库。

   ```powershell
   docker compose up -d db
   ```

4. 数据库就绪后，依次创建画像表、诊断结果表，启用 pgvector，再创建知识片段向量表、追踪表，最后执行账号迁移。前两张表已存在时可跳过对应命令，其余脚本可重复运行。已有追踪表的项目只需补跑最后一条。

   ```powershell
   Get-Content -Raw -Encoding UTF8 .\backend\schema.sql | docker compose exec -T db psql -U llm_user -d llm_learning -v ON_ERROR_STOP=1 --single-transaction -f -
   Get-Content -Raw -Encoding UTF8 .\backend\diagnostics_schema.sql | docker compose exec -T db psql -U llm_user -d llm_learning -v ON_ERROR_STOP=1 --single-transaction -f -
   Get-Content -Raw -Encoding UTF8 .\backend\enable_pgvector.sql | docker compose exec -T db psql -U llm_user -d llm_learning -v ON_ERROR_STOP=1 --single-transaction -f -
   Get-Content -Raw -Encoding UTF8 .\backend\knowledge_embeddings_schema.sql | docker compose exec -T db psql -U llm_user -d llm_learning -v ON_ERROR_STOP=1 --single-transaction -f -
   Get-Content -Raw -Encoding UTF8 .\backend\rag_traces_schema.sql | docker compose exec -T db psql -U llm_user -d llm_learning -v ON_ERROR_STOP=1 --single-transaction -f -
   Get-Content -Raw -Encoding UTF8 .\backend\auth_schema.sql | docker compose exec -T db psql -U llm_user -d llm_learning -v ON_ERROR_STOP=1 --single-transaction -f -
   ```

5. 启动后端。

   ```powershell
   & .\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8001 --reload
   ```

打开 [健康检查](http://127.0.0.1:8001/health)，预期返回 `{"status":"ok"}`。

### 注册和登录

在 [接口文档](http://127.0.0.1:8001/docs) 中，先调用 `POST /auth/register`，再用同一组 JSON 字段 `username` 和 `password` 调用 `POST /auth/login`。用户名为 3–32 位英文字母、数字或下划线，不区分大小写；密码为 12–128 个字符，不能全为空白。数据库只保存 Argon2id 哈希。

复制登录返回的 `access_token`，点 Swagger 的 **Authorize**，只粘贴令牌，再访问 `GET /auth/me` 核对账号。其他客户端需要发送 `Authorization: Bearer <access_token>`。JWT 有效期为 30 分钟，过期后重新登录。未配置至少 32 字节的签名密钥或认证数据库不可用时返回 `503`。

画像、诊断提交及记录、推荐、学习计划、两种模型问答、个人用量和追踪查询需要登录。未登录或令牌无效返回 `401`，重复注册返回 `409`。记录按令牌中的用户身份隔离；其他账号的记录和迁移前没有归属的旧记录一律返回 `404`。健康检查、公开题目、学习资料、知识检索和上下文预览无需登录。

#### 登录限流

已有认证表的项目需重新执行第 4 步的 `auth_schema.sql`，再重启服务。`POST /auth/login` 按来源 IP 限流。从首次通过格式校验的登录请求起，60 秒内最多尝试 10 次，成功和失败都计数。超限时不再校验密码，返回 `429`，响应头 `Retry-After` 给出剩余等待秒数。继续请求不会延长窗口，已有令牌仍可正常使用。

各服务进程共用 PostgreSQL 计数，表中只保存来源的带密钥摘要、次数和窗口截止时间。过期记录在后续登录时清理。同一出口 IP 的用户共享额度。来源以服务收到的客户端地址为准；使用反向代理时只信任受控代理提供的地址信息。

#### 服务端退出登录

已安装旧版认证模块时，先重新执行第 4 步的 `auth_schema.sql`，再重启后端。旧版令牌缺少唯一编号 `jti`，需要重新登录。

携带当前令牌调用 `POST /auth/logout`，成功返回 `204`，无响应正文。服务端只存储已撤销令牌的编号和原过期时间，不存 JWT 原文。后续使用该令牌访问受保护接口或再次退出都返回 `401`；同一账号的其他登录不受影响。每次成功退出时清理已过期的撤销记录。数据库不可用时返回 `503`，此时不能认定服务端已完成撤销。

#### Swagger 授权复测

修改本地 `.env` 后重启后端。若当前 PowerShell 已设置临时 `JWT_SECRET`，它会优先于文件配置；可在新终端启动后端。复测时，在每个接口下点击 **Try it out → Execute**。

| 操作 | 本地浏览器验收结果 |
| --- | --- |
| 未授权时请求 `GET /auth/me` | 401 |
| 用新用户名注册，再用相同凭据登录 | 注册 201，登录 200 |
| 在 **Authorize** 中粘贴令牌，点击 **Authorize → Close**，再次请求 `GET /auth/me` | 200，账号与注册结果一致 |
| 授权后提交合法的 `POST /profiles` 请求 | 201，画像归当前账号 |
| 执行 `POST /auth/logout`，先不要清除 Swagger 里的令牌 | 204 |
| 仍带原令牌重新执行 `GET /auth/me` | 401 |
| 点击 **Authorize → Logout → Close**，重新登录并授权后访问 `GET /auth/me` | 200 |

Swagger 弹窗的 **Logout** 只让当前页面停止携带令牌，不会自动调用服务端退出接口。先调用 `POST /auth/logout`，再清除客户端令牌。手动复测会保存账号和画像。

### 验证学习流程

1. 使用 `POST /profiles` 创建画像，记下返回的画像编号。
2. 使用 `GET /diagnostics/questions` 获取题目和选项。
3. 使用 `POST /diagnostics` 提交画像编号 `profile_id` 和答卷，记下返回的诊断编号 `id`。
4. 使用 `GET /diagnostics/{diagnostic_id}` 读取该诊断记录，核对分数和错题编号。
5. 使用 `GET /diagnostics/{diagnostic_id}/recommendations` 查看对应的练习建议。
6. 使用 `GET /diagnostics/{diagnostic_id}/learning-plan` 查看结合每周可用时间安排的练习任务，每项任务的 `resources` 列出了对应的官方资料。
7. 使用 `GET /learning-resources` 查看官方学习资料，或加上 `?topic=python`、`?topic=llm`、`?topic=rag` 按主题筛选。
8. 使用 `GET /learning-resources/search?q=RAG` 搜索资料。用空格分隔多个关键词时，每个词都需要匹配。没有匹配项时返回空列表。
9. 使用 `GET /knowledge/search?q=append` 检索知识片段。结果包含片段编号、正文和官方来源。直接匹配没有结果时，检索器会尝试改写已登记的常见说法，例如将“列表尾部”转换为“列表末尾”。
10. 使用 `POST /rag/context` 预览 RAG 上下文，例如提交 `{"question":"append 会修改原列表吗？","search_query":"append 列表"}`。返回带片段编号的 `context` 和 `citations`，供后续生成使用。找不到片段时返回 `insufficient_evidence`，正文和引用均为空。
11. 配置模型后，把同一个请求提交到 `POST /rag/answer`。它只将问题和检索片段发给模型，返回答案与实际引用的原文链接。证据不足时返回 `insufficient_evidence`。
12. 要对照向量检索效果，请先完成下方“生成知识片段向量”，再到 Swagger 中调用 `POST /rag/verified-answer`。只提交问题，例如 `{"question":"Python 列表的 append 方法会直接修改原列表吗？"}`，不需要手写检索词。

### 模型调用限流

已有数据库需重新执行第 4 步的 `auth_schema.sql` 并重启后端。每个账号从首次外部模型调用起，60 秒内最多调用 10 次。`POST /rag/answer` 和 `POST /rag/verified-answer` 共用额度，重新登录不会重置。每次请求模型前由 PostgreSQL 原子计数，调用失败也计数；本地检索、缺少模型配置和被限流拦截的调用不计数。

核验和生成各消耗一次。只剩一次时，核验通过后生成会被拦截，返回 `429` 和剩余等待秒数 `Retry-After`，追踪中 `model_calls` 为 1。计数存储不可用时返回 `503`，不发起该次模型调用。限流只约束在线问答的调用频率，不是费用上限，也不限制本地评测脚本。

### Token 用量统计

已有数据库需重新执行第 4 步的 `auth_schema.sql` 并重启后端。两种在线问答每发起一次外部模型调用，就在 `model_token_usage` 表中记录一行。关键词问答只有生成阶段，`trace_id` 为空；核验问答的核验和生成分别记为 `verification` 和 `generation`，共用同一个 `trace_id`。本地检索、被限流拦截的调用和本地评测脚本不记入账号用量。

输入和输出取自 [Chat Completions 响应](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create/) 的 `usage.prompt_tokens`、`usage.completion_tokens`，数据库相加得到 `total_tokens`。即使答案校验失败，仍记录已返回的用量。超时、缺少输入或输出、计数无效或服务商返回的总数与两项之和不符时，三项都记为 `NULL`（未知），不是零。用量表不保存问题、答案或密钥。写入失败时保留原问答结果，日志记录 `model_usage_save_failed`，不自动补写。

#### 查询个人累计用量

在 Swagger 中登录并授权后，执行 `GET /model-usage/me`，无需填写账号 ID。接口只汇总当前账号已保存的全部用量记录，不调用模型，也不消耗额度。未登录或令牌失效返回 `401`，数据库不可用返回 `503`。

例如，核验和生成分别消耗 150、200 个 Token，另一次调用用量未知，可能返回：

```json
{
  "model_calls": 3,
  "unknown_calls": 1,
  "prompt_tokens": 280,
  "completion_tokens": 70,
  "total_tokens": 350
}
```

`model_calls` 是调用次数，不是提问次数。`unknown_calls` 是其中用量未知的次数。输入、输出和总 Token 数只累加已知用量，未知次数大于零时总数不代表完整消耗。没有调用记录时五项均为 0；有记录但用量全部未知时，三个 Token 字段均为 `null`。

#### 按模型和执行阶段查询个人用量

授权后执行 `GET /model-usage/me/breakdown`。接口只读取当前账号的历史用量，不调用模型。每个实际出现的 `model` 和 `stage` 组合返回一行，按模型名排序，同一模型先列核验（`verification`），再列生成（`generation`）。没有记录时返回 `[]`，不补零行。

例如，上面的三次调用来自同一模型，未知用量发生在生成阶段，分项结果为：

| model | stage | model_calls | unknown_calls | prompt_tokens | completion_tokens | total_tokens |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| demo | verification | 1 | 0 | 120 | 30 | 150 |
| demo | generation | 2 | 1 | 160 | 40 | 200 |

各组沿用累计接口的统计口径：某组全部用量未知时，三个 Token 字段均为 `null`。示例中的 350 是已知 Token 数，不是完整消耗或费用。未登录或令牌失效返回 `401`，数据库不可用返回 `503`。

#### 在数据库中核对分项

在本地 PostgreSQL 中将下面的示例 UUID 换成 `GET /auth/me` 返回的 `id`，按配置的模型和阶段汇总。三个求和字段仅统计已知用量，`unknown_calls` 是用量未知的调用次数。

```sql
SELECT model, stage, COUNT(*) AS calls, COUNT(*) - COUNT(total_tokens) AS unknown_calls,
       SUM(prompt_tokens) AS known_input, SUM(completion_tokens) AS known_output,
       SUM(total_tokens) AS known_total
FROM model_token_usage
WHERE user_id = '00000000-0000-0000-0000-000000000000'
GROUP BY model, stage;
```

### 模型配置

在本地 `.env` 中填写 `OPENAI_API_KEY` 和 `OPENAI_MODEL`，再重启后端。`OPENAI_BASE_URL` 默认是 `https://api.openai.com/v1`。使用兼容服务时，选择支持 Chat Completions JSON 模式和 `max_completion_tokens` 的模型，并填写该服务的 API 根地址。密钥保存在本地 `.env`。

`/rag/answer` 找不到片段时不会请求模型。有片段但未配置模型时返回 `503`，模型请求失败或返回了无效引用时返回 `502`。

### 带证据核验的问答

`POST /rag/verified-answer` 使用本地 E5 编码问题，从 PostgreSQL 中检索同一模型版本下最相近的一个片段。第一次模型请求只核验问题与候选正文；程序检查引文逐字出现在原文中，再将问题、片段编号和这段引文交给模型生成答案。每个问题最多发起两次外部模型请求，可能产生费用。该接口不改变原有关键词问答。

- 回答成功：`status` 为 `answered`，`citations` 提供来源，`evidence_quote` 返回送入生成模型的原文。引文核验不保证最终答案完全正确。
- 依据不足：`status` 为 `insufficient_evidence`，引用为空，`evidence_quote` 为 `null`。核验不通过时不调用生成模型。可用“Python 列表末尾追加一个对象的均摊时间复杂度是多少？”测试这一分支。
- 依赖故障：检索不可用、未生成对应版本的索引或未配置模型时返回 `503`。外部模型调用失败、引文无法在原文找到或生成结果引用未知片段时返回 `502`，不把错误算作资料不足。

#### 查看一次问答的追踪记录

`POST /rag/verified-answer` 处理有效问题后，在正常回答和资料不足的响应中都返回 `trace`。用 `trace.trace_id` 在 Uvicorn 的 INFO 日志中搜索 `rag_trace`；如果问答阶段返回 429、502 或 503，使用响应头 `X-Trace-ID` 定位失败记录。请求参数校验未通过（422）时不进入问答流程。

- `passage_id` 和 `cosine_distance` 表示检索候选及其余弦距离。即使候选被拒绝也保留这两个值，不能把它们当作最终引用。
- `evidence_sufficient` 为核验结论，未取得有效结论时为 `null`。`outcome` 是整个流程的结果；即使核验通过，生成阶段仍可能拒答。
- `model_calls` 统计外部模型请求尝试次数，包括已发起但失败的调用，不包括本地 E5 编码。未配置模型时为 0，核验拒绝时为 1，核验并生成通常为 2。
- `stage_ms` 按毫秒记录实际执行的 `embedding`、`retrieval`、`verification`、`generation`。跳过的阶段不出现，出错的阶段保留耗时并标记在 `failed_stage`。`total_ms` 是问答处理总耗时，不含客户端网络传输。首次编码可能包含模型加载时间。

问答流程结束后，服务用独立事务将追踪元数据写入 PostgreSQL 的 `rag_traces` 表，包括正常回答、资料不足和执行出错的记录。`trace_id` 是唯一标识，重复写入保留第一条记录。`created_at` 为写入时间，`total_ms` 不含保存追踪记录的耗时。追踪表和追踪日志都不包含问题、答案、引文或密钥。

若追踪写入失败，原问答结果或错误码不变，服务日志会输出 `rag_trace_save_failed` 和追踪编号，记录不会自动补写。

#### 按编号查询历史追踪

在 Swagger 中打开 `GET /traces/{trace_id}`，点击 **Try it out**，填入核验问答返回的 `trace.trace_id` 或错误响应头 `X-Trace-ID`，再点击 **Execute**。UUID 可带或不带连字符，响应中的编号统一为 32 位小写十六进制。

查询成功时返回原追踪字段及写入时间 `created_at`，不重新检索或调用模型。编号合法但未找到自己的记录时返回 `404`，编号格式错误时返回 `422`，数据库不可用时返回 `503`。追踪表保存所属账号的内部编号用于权限校验，不在查询响应中返回该字段。

### 离线检索评测

在项目根目录运行以下命令，无需启动后端、数据库或配置模型密钥。

```powershell
& .\.venv\Scripts\python.exe -X utf8 -m evaluation.evaluate_retrieval
```

样例和人工标注的相关片段编号保存在 `evaluation/retrieval_cases.json`。脚本报告片段召回率、无答案时正确返回空列表的比例，以及结果完全匹配的比例，并列出发生漏检或多返回的用例。这组小样例用于建立检索基线，模型答案的质量需要另行评测。

### 生成知识片段向量

数据库初始化后，可以单独安装 CPU 嵌入依赖，并把知识片段转换成向量后写入 PostgreSQL。

```powershell
& .\.venv\Scripts\python.exe -m pip install -r .\backend\requirements-embeddings.txt
& .\.venv\Scripts\python.exe -X utf8 -m backend.index_knowledge
```

首次运行会下载约 470 MB 的模型权重，缓存在 `tmp/embeddings`。嵌入计算在本机完成。索引脚本使用 Multilingual E5 Small 生成 384 维向量，按模型版本和片段编号更新现有记录。

E5 对资料加 `passage:` 前缀，对用户问题加 `query:` 前缀，但两者都由同一个模型编码，才能比较向量距离。`/knowledge/search` 和 `/rag/answer` 仍使用关键词，`/rag/verified-answer` 使用向量索引。

### 对比关键词与向量检索

生成知识片段向量后，用同一组标注样例比较两种检索。该评测不改接口，也不调用生成模型。

```powershell
& .\.venv\Scripts\python.exe -X utf8 -m evaluation.compare_retrieval
```

评测记录有答案时首位片段是否命中、无答案时是否误返回，并显示最近片段的余弦距离（越小越相似）。不设阈值的向量检索只要索引非空就会给出最近片段，即使知识库没有答案。可对照两组距离，但不能用这组小样本确定上线拒答阈值。

首轮本地评测中，两种检索的首位命中均为 7/7；无答案时，关键词误返回 0/3、无阈值向量误返回 3/3。例如，无答案的「Python 并发」距离为 0.1432，比有答案的「列表尾部」的 0.1445 还小，单一距离上限无法同时拒绝前者并保留后者。

#### 留出集

`evaluation/retrieval_holdout_cases.json` 独立于上述基线，覆盖 Python 列表、LLM 上下文和 RAG 流程，含 12 道有依据的同义改写题和 12 道易混淆的无答案题。空标注表示当前知识片段不足以作答，不代表这个问题没有答案。用基线开发检索或拒答规则，用留出集检验效果，不按留出集的错题逐条修改规则。

```powershell
& .\.venv\Scripts\python.exe -X utf8 -m evaluation.compare_retrieval --holdout
```

#### 依据核验实验

已缓存 E5 模型并安装嵌入依赖后，在项目根目录运行：

```powershell
$env:HF_HUB_OFFLINE = '1'
& .\.venv\Scripts\python.exe -X utf8 -m evaluation.evaluate_evidence
```

脚本在内存中用与入库相同的标题和正文重算向量，取余弦相似度最高的片段，无需启动数据库或调用生成模型。每个片段有三条根据原文编写的标准问法，各附一段原文。脚本先检查引文确实存在，再比较用户问题和候选片段的标准问法，最高相似度达到预设的 0.90 才保留候选。标注仅用于计分。

| 数据集 | 有答案首位命中（核验前 → 后） | 无答案误返回（核验前 → 后） |
| --- | --- | --- |
| 基线 | 7/7 → 4/7 | 3/3 → 0/3 |
| 留出集 | 12/12 → 7/12 | 12/12 → 7/12 |

命中按片段编号计，不代表具体引文能回答问题。例如，“追加操作的均摊时间复杂度”匹配了“怎样在末尾添加元素”，但原文只说明操作效果，没有给出复杂度。留出集中误返回和正确命中各减少 5 次，未体现区分能力。此规则仅作实验，不用于线上拒答。

#### 大模型核验证据

默认运行仍然只做本地规则实验。加上 `--live` 后，脚本使用上述模型配置，逐题把问题和同一个首位候选的正文交给模型判断。两种核验并行比较，模型不接收标准问法、规则结果或人工标注。当前两组共 34 题，完整运行会发起 34 次模型请求，可能产生费用。`HF_HUB_OFFLINE` 只限制本地嵌入模型下载，不会阻止这些请求。

```powershell
& .\.venv\Scripts\python.exe -X utf8 -m evaluation.evaluate_evidence --live
```

模型认为依据充分时，必须给出候选正文中连续出现的非空引文；依据不足时必须返回空引文。请求失败、格式不合法或引文校验失败会中止评测并以非零状态退出，不算成功拒答。命中仍按片段编号计分，引文确实存在不等于它足以回答问题。

首次真实模型对照（同一批候选，34 次请求全部完成）：

| 数据集 | 标准问法命中 | 模型核验命中 | 标准问法误返回 | 模型核验误返回 |
| --- | --- | --- | --- | --- |
| 基线 | 4/7 | 5/7 | 0/3 | 0/3 |
| 留出集 | 7/12 | 11/12 | 7/12 | 0/12 |

模型误拒了基线中的「token 上下文」「模型」，以及留出集中询问模型阅读容量计量单位的问题。后者的候选原文明确提到了 token。这是一次小样本检索核验实验，不能据此推断生成答案的正确率或上线后的误返回率。

### RAG 问答评测

在项目根目录运行以下命令。第一条只校验 `evaluation/answer_cases.json`，第二条读取本地模型配置并实际发起推理请求。

```powershell
& .\.venv\Scripts\python.exe -X utf8 -m evaluation.evaluate_answers
& .\.venv\Scripts\python.exe -X utf8 -m evaluation.evaluate_answers --live
```

评测检查回答状态、引用编号和答案要点，并逐条报告未通过的原因。样例中的每个关键词组代表一个必需的要点，组内命中任一表述即可。关键词命中只提供初步信号，事实是否准确、结论是否受到引用支持仍需人工核对。真实评测出现失败时，脚本以非零状态码退出。
