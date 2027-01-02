import Foundation

/// 演示模式全栈内存数据（开启「用演示数据」或 -demo 时启用，完全不连家里服务、不写磁盘缓存、零真实隐私信息）。
/// 覆盖 Molo 2.0 全部核心链路：
/// 1. 「今日」时间流 + Apple Watch 睡眠 / 心率 / HRV / 运动 + 结构化场景标记 + 单段详情
/// 2. 「总结」每日双复盘（Codex 主视角 + Gemini 第二视角 + 待办审批 + 标记）
/// 3. 「周期」周报 / 月报 / 年报 / 自定义区间专项复盘（含现场模拟生成与删除）
/// 4. 「经验库」待审批收件箱 / 工作经验 / 社交秘诀 / 亲密关系（含现场认可/编辑/删除）
/// 5. 「人物画像」虚构关键人物列表
enum DemoV5 {
    static var on = Config.demo {
        didSet {
            if on { ensureInitialized() }
        }
    }

    private static let lock = NSLock()
    private static var initialized = false
    private static var marksByDate: [String: [[String: Any]]] = [:]
    private static var todosByDate: [String: [[String: Any]]] = [:]
    private static var playbookCards: [[String: Any]] = []
    private static var periodicStore: [[String: Any]] = []
    private static var personasStore: [[String: Any]] = []

    private static func dayKey(_ offsetDays: Int = 0) -> String {
        let cal = Calendar.current
        let d = cal.date(byAdding: .day, value: offsetDays, to: Date()) ?? Date()
        return MoloMeta.dateKey(d)
    }

    private static func at(_ h: Int, _ m: Int, offsetDays: Int = 0) -> Int {
        let cal = Calendar.current
        let d = cal.date(byAdding: .day, value: offsetDays, to: Date()) ?? Date()
        return Int(cal.startOfDay(for: d).timeIntervalSince1970 * 1000) + (h * 60 + m) * 60_000
    }

    private static func queryParam(_ path: String, _ name: String) -> String? {
        guard let qIdx = path.firstIndex(of: "?") else { return nil }
        let query = String(path[path.index(after: qIdx)...])
        for part in query.split(separator: "&") {
            let kv = part.split(separator: "=", maxSplits: 1)
            if kv.count == 2 && String(kv[0]) == name {
                return String(kv[1]).removingPercentEncoding ?? String(kv[1])
            }
        }
        return nil
    }

    // MARK: - 内存演示数据初始化（全虚构人设：陈屿 / 周明 / 林航 / 苏晚）

    private static func ensureInitialized() {
        lock.lock()
        defer { lock.unlock() }
        guard !initialized else { return }
        initialized = true

        let d0 = dayKey(0)
        let d1 = dayKey(-1)
        let d2 = dayKey(-2)

        personasStore = [
            [
                "speaker_id": "demo_partner",
                "display_name": "苏晚",
                "relation": "partner",
                "persona_note": "看重情绪先被接住再讨论方案；下班疲惫时不急着给建议，先共情沟通效果最好。",
                "voice_enrolled": true,
                "voice_samples": 4,
                "voice_seconds": 38.5,
            ],
            [
                "speaker_id": "demo_boss",
                "display_name": "周明",
                "aliases": ["周总", "明哥"],
                "relation": "direct_boss",
                "persona_note": "产品研发总监，偏好「结论先行 + 风险边界 + 备选方案」，讨厌空泛承诺。",
                "voice_enrolled": true,
                "voice_samples": 3,
                "voice_seconds": 29.0,
            ],
            [
                "speaker_id": "demo_lin",
                "display_name": "林航",
                "relation": "colleague",
                "persona_note": "固件架构师，技术扎实但较内敛，1对1私下聊往往能听到最真实的风险判断。",
                "voice_enrolled": true,
                "voice_samples": 3,
                "voice_seconds": 31.2,
            ],
        ]

        marksByDate = [
            d0: [
                [
                    "mark_id": "demo-mk-1",
                    "date": d0,
                    "start_ms": at(9, 30),
                    "end_ms": at(10, 45),
                    "tag": "meeting",
                    "location": "会议室",
                    "title": "Q4 硬件续航方案评审",
                    "note": "周明、林航参会，明确 32 小时待机目标与方案 A 路径",
                    "exclude_from_review": 0,
                    "source": "ios",
                ],
                [
                    "mark_id": "demo-mk-2",
                    "date": d0,
                    "start_ms": at(12, 10),
                    "end_ms": at(13, 15),
                    "tag": "one_on_one",
                    "location": "西岸咖啡馆",
                    "title": "和林航 1对1 对齐低功耗与测试周期",
                    "note": "先把灯效联动延后，保核心蓝牙稳定性",
                    "exclude_from_review": 0,
                    "source": "ios",
                ],
                [
                    "mark_id": "demo-mk-3",
                    "date": d0,
                    "start_ms": at(19, 20),
                    "end_ms": at(20, 20),
                    "tag": "relationship",
                    "location": "滨江步道",
                    "title": "晚饭后散步聊下月川西行程",
                    "note": "不排特种兵行程，留一天湖边放空",
                    "exclude_from_review": 0,
                    "source": "ios",
                ],
                [
                    "mark_id": "demo-mk-4",
                    "date": d0,
                    "start_ms": at(21, 15),
                    "end_ms": at(21, 45),
                    "tag": "entertainment",
                    "location": "家里",
                    "title": "刷播客与短视频（复盘跳过）",
                    "note": "纯放松内容，已标过滤省 Token",
                    "exclude_from_review": 1,
                    "source": "ios",
                ],
            ],
            d1: [
                [
                    "mark_id": "demo-mk-y1",
                    "date": d1,
                    "start_ms": at(10, 0, offsetDays: -1),
                    "end_ms": at(11, 30, offsetDays: -1),
                    "tag": "meeting",
                    "location": "实验楼",
                    "title": "第一轮功耗摸底与天线净空测试",
                    "note": "记录 40ms 合包与休眠唤醒波形",
                    "exclude_from_review": 0,
                    "source": "ios",
                ],
            ],
            d2: [
                [
                    "mark_id": "demo-mk-y2",
                    "date": d2,
                    "start_ms": at(15, 0, offsetDays: -2),
                    "end_ms": at(16, 15, offsetDays: -2),
                    "tag": "social",
                    "location": "外出",
                    "title": "拜访结构件试产厂技术负责人",
                    "note": "确认哑光表面工艺与公差底线",
                    "exclude_from_review": 0,
                    "source": "ios",
                ],
            ],
        ]

        let tomorrowKey = dayKey(1)
        todosByDate = [
            d0: [
                [
                    "todo_id": "demo-td-1",
                    "date": d0,
                    "category": "work",
                    "title": "上午 09:30 前把方案 A 实测功耗曲线与风险清单发给周明",
                    "due_date": tomorrowKey,
                    "due_time": "07:30",
                    "status": "synced",
                    "version": 1,
                    "source_quote": "明天上午九点半前我把实测数据和风险清单打包发您。",
                ],
                [
                    "todo_id": "demo-td-2",
                    "date": d0,
                    "category": "work",
                    "title": "下班前把冻结外框的 STEP 文件发试产厂排期",
                    "due_date": tomorrowKey,
                    "due_time": "07:30",
                    "status": "synced",
                    "version": 1,
                    "source_quote": "今天下班前我先发一版冻结外框的 STEP 给厂里排期。",
                ],
                [
                    "todo_id": "demo-td-3",
                    "date": d0,
                    "category": "life",
                    "title": "和团队对齐下月川西旅行的年假排期",
                    "due_date": tomorrowKey,
                    "due_time": "07:30",
                    "status": "candidate",
                    "version": 1,
                    "source_quote": "我明天把休假排期先和团队对齐一下。",
                ],
            ],
            d1: [
                [
                    "todo_id": "demo-td-y1",
                    "date": d1,
                    "category": "work",
                    "title": "整理 40ms 合包与 20ms 对比功耗表供次日评审",
                    "due_date": d0,
                    "due_time": "07:30",
                    "status": "synced",
                    "version": 1,
                    "source_quote": "明早评审前把两组电流对比拉成一页表。",
                ],
            ],
            d2: [],
        ]

        playbookCards = [
            [
                "card_id": "demo-pb-inbox-1",
                "display_category": "relationship",
                "date": d0,
                "topic": "亲密关系节奏",
                "title": "高压工作日下班后，先做 3 分钟情绪缓冲再聊安排",
                "insight": "晚上散步时主动说出「今天下午评审差点抢话」，立刻化解了白天回消息简短带来的误会，随后讨论旅行节奏非常顺畅。",
                "actionable_rule": "白天高强度开会后，见面先用一句透明状态同步（如「今天开会有点耗电，先缓五分钟」）替代沉默。",
                "source_quote": "你今天下午是不是又开会开得脑壳疼？看你回消息都特别简短。",
                "status": "pending",
                "version": 1,
            ],
            [
                "card_id": "demo-pb-work-1",
                "display_category": "work",
                "date": d0,
                "topic": "硬件评审与向上汇报",
                "title": "遇到进度施压时，用「先冻结外框 + 后补内部公差」做分阶段解耦",
                "insight": "面对模具排期紧张，硬顶「还没测完不能发」容易激化矛盾；把已锁定的 95% 外框先行释放给工厂排期，既守住了质量底线，又给了总监确定性。",
                "actionable_rule": "向上汇报卡点前，永远自带一个「先行解锁 80% 依赖 + 明确剩余 20% 截止日」的折中方案。",
                "source_quote": "今天下班前我先发一版冻结外框的 STEP 给厂里排期，内部卡扣周四补最终公差。",
                "status": "active",
                "version": 1,
            ],
            [
                "card_id": "demo-pb-work-2",
                "display_category": "work",
                "date": d1,
                "topic": "研发项目",
                "title": "需求与测试周期冲突时，果断砍次要体验保核心稳定性",
                "insight": "提前通过 1对1 排雷听出核心风险，用书面口径对齐延后次要需求，换取压测窗口与团队信任。",
                "actionable_rule": "重大需求或评审后 2 小时内，先与关键执行人确认技术风险与前置依赖，再以书面明确核心交付口径与延后边界。",
                "source_quote": "要不咱们先保核心续航和蓝牙稳定性，把次要灯效联动挪到下一个小版本？",
                "status": "active",
                "version": 1,
                "is_principle": 1,
                "evidence_count": 5,
                "evidence": [
                    ["card_id": "ev-w2-1", "date": d0, "title": "Q4 硬件续航方案评审保核心指标", "source_quote": "先保核心续航和蓝牙稳定性，次要灯效下个小版本再做。"],
                    ["card_id": "ev-w2-2", "date": d1, "title": "试产前 1对1 排查天线良率风险", "source_quote": "你这边压测还缺两天，我把次要改动先挡住。"],
                ],
            ],
            [
                "card_id": "demo-pb-work-3",
                "display_category": "work",
                "date": d2,
                "topic": "客户沟通",
                "title": "对外协作与验收标准必须落到可测量边界与书面确认",
                "insight": "口头定性描述极易返工和扯皮；量化边界与留痕能让协作提速一倍。",
                "actionable_rule": "对外协或客户交付任何定性需求，动工前必须翻译成可测量指标、风险边界与截止时间，并留书面确认单。",
                "source_quote": "表面按粗纹哑光样板 B2 验收，按键触发行程控制在 0.6±0.1mm。",
                "status": "active",
                "version": 1,
                "is_principle": 1,
                "evidence_count": 3,
                "evidence": [
                    ["card_id": "ev-w3-1", "date": d2, "title": "结构件外协公差书面锁定", "source_quote": "按样板 B2 验收，行程 0.6±0.1mm。"],
                ],
            ],
            [
                "card_id": "demo-pb-social-1",
                "display_category": "social",
                "date": d0,
                "topic": "领导沟通",
                "title": "高压评审先稳情绪与对齐目标，再给选项与约束边界",
                "insight": "察觉语气变急时停 2 秒致歉并复述对方核心关切，能瞬间卸下防备。",
                "actionable_rule": "高压汇报被追问时，先复述领导最关心的交付目标，再给出 2 个带风险边界的可选方案，避免情绪化抢话。",
                "source_quote": "抱歉我刚才急了打断您——您说得对，今天下班前我先发一版冻结外框。",
                "status": "active",
                "version": 1,
                "is_principle": 1,
                "evidence_count": 4,
                "evidence": [
                    ["card_id": "ev-s1-1", "date": d0, "title": "高压方案评审当场稳住节奏", "source_quote": "抱歉刚才急了打断您，下班前先发冻结版。"],
                ],
            ],
            [
                "card_id": "demo-pb-social-2",
                "display_category": "social",
                "date": d2,
                "topic": "工作推进",
                "title": "请教专家或跨组协作前，先亮出自己做完的对比实验",
                "insight": "带着实测数据与对比表沟通，对方会从应付接待立刻切入深度解决。",
                "actionable_rule": "向专家或跨部门求助时，用「我已做完 A/B 对比，当前卡在 C 变量」开场，不空手提问。",
                "status": "active",
                "version": 1,
                "is_principle": 1,
                "evidence_count": 2,
                "evidence": [[String: Any]](),
            ],
            [
                "card_id": "demo-pb-rel-1",
                "display_category": "relationship",
                "date": d1,
                "topic": "亲密关系",
                "title": "规划生活与出行时，先对齐「想要的感觉」再排具体安排",
                "insight": "生活计划套用项目甘特图容易给对方压迫感，先接情绪再留白更松弛。",
                "actionable_rule": "和伴侣商量周末或出行时，先问对方最期待的状态与情绪需求，每天最多锁 1 个核心锚点，其余留白。",
                "source_quote": "川西那趟我想多留一天在湖边发呆，别排太满。",
                "status": "approved",
                "version": 1,
                "is_principle": 1,
                "evidence_count": 3,
                "evidence": [
                    ["card_id": "ev-r1-1", "date": d1, "title": "休假行程讨论改掉特种兵思维", "source_quote": "想多留一天在湖边发呆，别排太满。"],
                ],
            ],
            [
                "card_id": "demo-pb-rel-2",
                "display_category": "relationship",
                "date": d2,
                "topic": "日常正向反馈",
                "title": "把心里认可的细节直接说出口，而不是默认对方知道",
                "insight": "主动夸了一句对方提前做好的攻略结构清晰，对方明显开心了一整晚。",
                "actionable_rule": "每周至少 2 次针对具体小事说出「谢谢你提前想到这个，让我省心很多」。",
                "status": "approved",
                "version": 1,
            ],
        ]

        let cal = Calendar.current
        let todayDate = Date()
        let curYear = cal.component(.year, from: todayDate)
        let curMonth = cal.component(.month, from: todayDate)
        let prevMonthDate = cal.date(byAdding: .month, value: -1, to: todayDate) ?? todayDate
        let prevMonthStr = String(format: "%04d-%02d", cal.component(.year, from: prevMonthDate), cal.component(.month, from: prevMonthDate))
        let curMonthStr = String(format: "%04d-%02d", curYear, curMonth)
        let wkStart = dayKey(-4)
        let wkEnd = dayKey(0)
        let prevWkStart = dayKey(-11)
        let prevWkEnd = dayKey(-5)
        let tueStr = dayKey(-1)
        let wedStr = dayKey(0)

        periodicStore = [
            // 周报
            [
                "period_key": "weekly:\(curYear)-W52",
                "period_type": "weekly",
                "start_date": wkStart,
                "end_date": wkEnd,
                "status": "done",
                "provider": "codex",
                "model": "gpt-6.3-astra",
                "summary": [
                    "title": "",
                    "focus_topic": "",
                    "headline": "本周围绕「硬件 32h 续航攻坚」跑通了方案冻结，并在高压评审中练出了「先停 2 秒 + 分阶段解耦」的稳态沟通。",
                    "work_summary": [
                        "40ms 蓝牙合包实测降耗 28% 且零丢包，确认方案 A 为量产主路径。",
                        "主动砍掉次要灯效联动，为固件通宵压测腾出关键缓冲窗。",
                        "面对试产厂排期压力，采用「先发冻结外框 STEP + 后补内部卡扣公差」成功解锁模具排期。",
                    ],
                    "life_and_social": [
                        "周三傍晚 38 分钟滨江快走显著拉回 HRV（从评审时 41ms 恢复到 69ms）。",
                        "和苏晚达成川西旅行「每天只定 1 个锚点、留一天湖边放空」共识，亲密氛围松弛。",
                    ],
                    "recurring_patterns": [
                        "心率轨迹显示：上午 09:30–11:30 表达最清晰平稳（66 bpm），14:00 后的跨组施压会最易触发急躁抢话。",
                        "工程师真话多出现在会后非正式 1对1，正式大评审上容易报喜不报忧。",
                    ],
                    "growth_wins": [
                        "现场察觉自己打断周明后，2 秒内主动致歉并抛出折中方案，沟通成熟度明显跃升。",
                        "坚持用 Molo 场景标记隔离娱乐刷视频时段，复盘信噪比显著提升。",
                    ],
                    "next_period_focus": [
                        "把「冻结外框先排期」沉淀为团队试产标准 checklist。",
                        "下午高压会前固定看一眼 1 句话备忘：先复述对方目标，再讲技术约束。",
                        "周内至少保留 3 次傍晚 30 分钟快走，防止高压累积到周末。",
                    ],
                ],
            ],
            [
                "period_key": "weekly:\(curYear)-W51",
                "period_type": "weekly",
                "start_date": prevWkStart,
                "end_date": prevWkEnd,
                "status": "done",
                "provider": "codex",
                "model": "gpt-6.3-astra",
                "summary": [
                    "title": "",
                    "focus_topic": "",
                    "headline": "上周完成试产供应商筛选与结构件公差摸底，为本周集中攻坚铺平了数据底座。",
                    "work_summary": [
                        "完成 3 家结构件厂打样对比，锁定哑光表面工艺与卡扣公差基准。",
                        "梳理出蓝牙断连自愈与离线队列压测指标，明确验收口径。",
                    ],
                    "life_and_social": [
                        "周末聚餐尝试「先亮实验对比再请教专家」，收获远超预期。",
                        "连续两晚熬夜过方案导致睡眠跌破 6 小时，次日下午专注度明显下降。",
                    ],
                    "recurring_patterns": [
                        "一旦进入临近交付期，容易把项目排期习惯带进周末家庭安排里。",
                    ],
                    "growth_wins": [
                        "建立「每场外协沟通必须留数字验收标准」的习惯，避免返工扯皮。",
                    ],
                    "next_period_focus": [
                        "下周严守 23:45 前入睡红线，优先保障深睡与次日决策质量。",
                    ],
                ],
            ],
            // 月报
            [
                "period_key": "monthly:\(curMonthStr)",
                "period_type": "monthly",
                "start_date": "\(curMonthStr)-01",
                "end_date": wkEnd,
                "status": "done",
                "provider": "codex",
                "model": "gpt-6.3-astra",
                "summary": [
                    "title": "",
                    "focus_topic": "",
                    "headline": "本月从「单点技术救火」彻底转向「系统化节奏掌控」：硬件续航、试产排期与亲密生活三条线首次实现同频稳定。",
                    "work_summary": [
                        "硬件主线完成从原型验证 → 32h 续航方案锁定 → 外壳外框冻结的连续三级跳。",
                        "跨部门协作逐步形成「会前 1对1 排雷 + 会上结论先行 + 会后书面边界」三板斧。",
                        "累计沉淀 11 条高复用工作经验卡，核心项目返工率较上月下降约 40%。",
                    ],
                    "life_and_social": [
                        "本月平均睡眠回升至 7 小时 05 分，傍晚快走成为最有效的情绪切换阀。",
                        "亲密关系沟通从「讲道理给方案」转向「先同步状态、先接情绪」，摩擦次数减半。",
                    ],
                    "recurring_patterns": [
                        "每次连续 2 天睡眠不足 6.5 小时，次日下午必然出现评审语气偏硬的信号。",
                        "用「场景标记 + 娱乐过滤」标注后，每日复盘提炼准确度明显高于纯自动切段。",
                    ],
                    "growth_wins": [
                        "面对高层质疑不再本能防御，能用分阶段解耦方案把压力转化为推进杠杆。",
                        "开始有意识地把每次 1对1 对话里的隐性风险前置消化。",
                    ],
                    "next_period_focus": [
                        "下月紧盯首批试产良率复盘，把公差经验反哺进内部设计规范。",
                        "完成川西年假充电，验证团队在自己离岗 4 天时的自运转能力。",
                    ],
                ],
            ],
            [
                "period_key": "monthly:\(prevMonthStr)",
                "period_type": "monthly",
                "start_date": "\(prevMonthStr)-01",
                "end_date": "\(prevMonthStr)-30",
                "status": "done",
                "provider": "gemini",
                "model": "gemini-4-neon-high",
                "summary": [
                    "title": "",
                    "focus_topic": "",
                    "headline": "上月是高密度试错期，摸清了续航瓶颈与跨组协同痛点，明确了本月聚焦主线。",
                    "work_summary": [
                        "完成第一代原型机连续 14 天全天候佩戴测试，定位出 3 处关键功耗漏点。",
                        "推动固件、结构、采购三方建立统一周同步节奏。",
                    ],
                    "life_and_social": [
                        "工作节奏偏紧时容易忽略晚间情绪切换，月底开始引入睡前复盘意识。",
                    ],
                    "recurring_patterns": [
                        "多线并行时容易对次要功能过度完美主义，挤占核心压测时间。",
                    ],
                    "growth_wins": [
                        "敢于公开暴露早期原型缺陷，反而赢得了团队更坦诚的技术讨论。",
                    ],
                    "next_period_focus": [
                        "次月做减法：死守核心续航与稳定性，次要需求统一进下一版池。",
                    ],
                ],
            ],
            // 年报
            [
                "period_key": "yearly:\(curYear)",
                "period_type": "yearly",
                "start_date": "\(curYear)-01-01",
                "end_date": "\(curYear)-12-31",
                "status": "done",
                "provider": "codex",
                "model": "gpt-6.3-astra",
                "summary": [
                    "title": "\(curYear) 年度个人成长与项目总复盘",
                    "focus_topic": "",
                    "headline": "这一年最大的跃迁不是多做了几个版本，而是从「靠硬拼熬夜兜底的骨干工程师」，进化为「懂取舍、稳控场、能带节奏的产品架构师」。",
                    "work_summary": [
                        "全年主导完成 2 代硬件架构迭代，核心待机续航从 12 小时突破至 32 小时以上，建立完整功耗与结构试产验收体系。",
                        "向上沟通完成关键升级：从汇报「做了多少苦劳」转向「结论 + 风险边界 + 分阶段解耦选项」，高层决策一次通过率显著提升。",
                        "全年通过 Molo 沉淀 42 条经实战检验的经验法则，逐步形成个人《研发管理与跨组协同手册》。",
                    ],
                    "life_and_social": [
                        "体能与生理数据（睡眠、HRV、心率峰值）首次与情绪波动建立起可观测闭环——看懂了自己「缺觉 → 下午急躁」的固定触发链。",
                        "与苏晚的相处从「各自消化压力」走向「坦诚状态同步 + 留白式共同规划」，关系安全感与松弛感达到近三年新高。",
                    ],
                    "recurring_patterns": [
                        "上半年反复踩坑「什么都想一次做完美」导致尾声抢工期；下半年学会主动砍次要特性后，交付质量与心态同步反转。",
                        "在公开大评审上容易防御心过重，而会后 1对1 深度交流几乎每次都能挖出最值钱的解法。",
                    ],
                    "growth_wins": [
                        "把「察觉情绪抬头 → 停 2 秒 → 复述对方目标」从书本道理练成了肌肉记忆。",
                        "坚持每天 5 分钟翻看 Molo 双视角复盘，让隐性对话经验真正变成可检索的复利资产。",
                    ],
                    "next_period_focus": [
                        "明年将个人经验库进一步提炼为团队级设计评审模板，放大杠杆而不是靠个人救火。",
                        "把「每周 3 次有氧 + 睡眠 ≥ 7h」设为全年硬指标，用好身体托住高强度思考。",
                        "拓展 3~5 位行业外跨界交流对象，打破单一工科思维同温层。",
                    ],
                ],
            ],
            // 自定义区间专项复盘
            [
                "period_key": "custom:\(tueStr)_to_\(wedStr)_sprint",
                "period_type": "custom",
                "start_date": tueStr,
                "end_date": wedStr,
                "status": "done",
                "provider": "codex",
                "model": "gpt-6.3-astra",
                "summary": [
                    "title": "周二至周三 · 硬件续航集中攻坚两天专项复盘",
                    "focus_topic": "两天集中办公续航与试产定版",
                    "headline": "两天高密度集中办公成功把续航与模具排期两颗硬钉子全部拔掉，核心胜负手是「中午 1对1 排雷 + 下午外框先冻结」。",
                    "work_summary": [
                        "Day 1（\(tueStr)）：在实验楼完成 40ms 合包与休眠电流摸底，拿到 28% 降耗硬数据，直接消除了路线分歧。",
                        "Day 2（\(wedStr) 上午）：Q4 评审会 75 分钟高效定调，锁定方案 A 与 32 小时目标，明确次日 09:30 数据交付点。",
                        "Day 2（\(wedStr) 午间与下午）：西岸咖啡 1对1 听出林航对测试周期的顾虑，果断把灯效联动后移；下午用「先发冻结外框 STEP」化解周明对节前试产的担忧。",
                    ],
                    "life_and_social": [
                        "两天高强度运转中，Day 2 下午心率飙至 99 bpm（HRV 降至 41ms）是压力拐点，傍晚 38 分钟滨江快走及时把状态拉回稳态。",
                        "晚间向苏晚坦诚交代白天高压状态，避免了冷场误会。",
                    ],
                    "recurring_patterns": [
                        "连续两天密集攻坚时，Day 2 下午 14:30 前后是最容易情绪上头的脆弱窗口。",
                        "用户亲手打的 4 条场景标记（会议室/西岸咖啡/滨江步道/娱乐过滤）让跨天因果链还原非常完整。",
                    ],
                    "growth_wins": [
                        "集中办公采用「第一天拿实测数据 → 第二天定方案并解耦排期」的两日节奏极高效，值得复制到下次重大节点。",
                    ],
                    "next_period_focus": [
                        "明早 09:30 前交付方案 A 功耗曲线与风险清单，闭环本次两天攻坚。",
                        "周四前补齐内部卡扣最终公差给试产厂，跟踪通宵固件压测零丢包结果。",
                    ],
                ],
            ],
            [
                "period_key": "custom:\(dayKey(-6))_to_\(dayKey(-5))_trip",
                "period_type": "custom",
                "start_date": dayKey(-6),
                "end_date": dayKey(-5),
                "status": "done",
                "provider": "gemini",
                "model": "gemini-4-neon-high",
                "summary": [
                    "title": "上周末短途出行与亲密沟通复盘",
                    "focus_topic": "周末短途放松与沟通节奏",
                    "headline": "两天不带电脑的轻旅行验证了「每天只留 1 个核心安排」的松弛节奏，睡眠与情绪恢复效果极佳。",
                    "work_summary": [
                        "周末完全离线未处理零碎消息，反而周一上午灵感产出最高。",
                    ],
                    "life_and_social": [
                        "路途中遇到餐厅排队 40 分钟没有互相埋怨，随手换到附近小馆反而聊得很开心。",
                        "两人明确了下月川西行的核心诉求：看风景 + 留白发呆，不打卡赶路。",
                    ],
                    "recurring_patterns": [
                        "提前降低对「完美行程」的执念，出行幸福感反而成倍上升。",
                    ],
                    "growth_wins": [
                        "把工作中的「效率优先」关在门外，周末真正做到高质量陪伴。",
                    ],
                    "next_period_focus": [
                        "下月长途旅行沿用「每日单锚点 + 弹性半天」原则。",
                    ],
                ],
            ],
        ]
    }

    // MARK: - 统一 Demo 路由（覆盖原 v5 接口 + 全部 Molo 2.0 复盘/周期/经验/标记接口）

    static func response(_ path: String, method: String = "GET", json: [String: Any] = [:]) -> Data? {
        ensureInitialized()
        let p = path.split(separator: "?").first.map(String.init) ?? path
        let o: Any?
        switch (method, p) {
        // --- Molo 2.0 总结 / 复盘 / 周期 / 经验库 / 标记 / 人物 ---
        case ("GET", "/v1/days"):
            o = ["days": [
                dayKey(0): ["recorded_ms": 48_960_000, "sentences": 20],
                dayKey(-1): ["recorded_ms": 42_120_000, "sentences": 18],
                dayKey(-2): ["recorded_ms": 38_400_000, "sentences": 14],
            ]]
        case ("GET", "/v1/scene"):
            let reqDate = queryParam(path, "date") ?? dayKey(0)
            let reqA = Int(queryParam(path, "a") ?? "") ?? 0
            o = sceneDetail(dateStr: reqDate, a: reqA)
        case ("GET", "/v1/molo/reviews"):
            o = moloReviewsList()
        case ("GET", "/v1/molo/review"):
            let d = queryParam(path, "date") ?? dayKey(0)
            o = moloReviewDetail(dateStr: d)
        case ("GET", "/v1/molo/jobs"):
            o = ["ok": true, "jobs": []]
        case ("GET", "/v1/molo/status"), ("GET", "/v1/status"):
            o = ["ok": true, "pending_chunks": 0, "pending_ms": 0, "processing_chunks": 0, "buffered_chunks": 0, "failed_chunks": 0, "sentences": 20]
        case ("GET", "/v1/molo/health_sync"):
            let ms = Int(Date().timeIntervalSince1970 * 1000)
            o = ["mode": "icloud", "last_scan": ms, "last_export": ms, "last_import": ms,
                 "files": 3, "latest": ["hr": ms, "sleep": ms - 3600000]]
        case ("GET", "/v1/molo/reminder_prefs"):
            o = ["ok": true, "reminders": [
                "enabled": true, "default_hour": 7, "default_minute": 30, "first_time": "07:30",
                "second_enabled": true, "second_hour": 8, "second_minute": 0, "second_time": "08:00",
                "weekend_mode": "off", "weekend_hour": 9, "weekend_minute": 30,
                "weekend_second_enabled": false, "weekend_second_hour": 10, "weekend_second_minute": 0,
                "weekend_summary_label": "不提醒", "apple_due_time": "08:00", "early_offset_min": 30,
                "summary_label": "工作日 07:30 · 08:00",
            ]]
        case ("GET", "/v1/molo/marks"):
            let d = queryParam(path, "date") ?? dayKey(0)
            lock.lock()
            let list = marksByDate[d] ?? []
            lock.unlock()
            o = ["ok": true, "marks": list]
        case ("POST", "/v1/molo/marks"):
            o = upsertDemoMark(json)
        case ("POST", "/v1/molo/marks/delete"):
            o = deleteDemoMark(json)
        case ("GET", "/v1/molo/speakers"):
            lock.lock()
            let list = personasStore
            lock.unlock()
            o = ["ok": true, "supports_aliases": true, "personas": list]
        case ("POST", "/v1/molo/speakers"):
            lock.lock()
            let sid = json["speaker_id"] as? String ?? "demo_" + UUID().uuidString
            let index = personasStore.firstIndex { $0["speaker_id"] as? String == sid }
            var person = index.map { personasStore[$0] } ?? ["speaker_id": sid]
            for field in ["display_name", "aliases", "relation", "persona_note"] {
                if let value = json[field] { person[field] = value }
            }
            if let index { personasStore[index] = person } else { personasStore.append(person) }
            lock.unlock()
            o = ["ok": true, "persona": person]
        case ("POST", "/v1/molo/speakers/delete"):
            lock.lock()
            personasStore.removeAll { ($0["speaker_id"] as? String) == (json["speaker_id"] as? String) }
            lock.unlock()
            o = ["ok": true]
        case ("GET", "/v1/molo/playbooks"):
            o = moloPlaybooksResp()
        case ("POST", "/v1/molo/playbooks/action"):
            o = applyDemoPlaybookAction(json)
        case ("POST", "/v1/molo/playbooks/create"):
            o = createDemoPlaybookCard(json)
        case ("POST", "/v1/molo/playbooks/distill"):
            o = ["ok": true, "message": "演示模式：经验已完成精炼合并"]
        case ("POST", "/v1/molo/todos/action"):
            o = applyDemoTodoAction(json)
        case ("GET", "/v1/molo/periodic"):
            let pt = queryParam(path, "type")
            lock.lock()
            let list = pt == nil ? periodicStore : periodicStore.filter { ($0["period_type"] as? String) == pt }
            lock.unlock()
            o = ["ok": true, "periodic": list]
        case ("POST", "/v1/molo/periodic/generate"):
            o = generateDemoPeriodic(json)
        case ("POST", "/v1/molo/periodic/delete"):
            o = deleteDemoPeriodic(json)
        case ("GET", "/v1/molo/mirrors"):
            o = demoMirrorsResponse()
        case ("POST", "/v1/molo/mirrors/generate"):
            o = ["ok": true, "already_running": false, "message": "演示模式：人物志已更新"]
        case ("POST", "/v1/molo/reviews/rerun"):
            o = ["ok": true, "already_running": false, "message": "演示模式：已刷新复盘视图"]

        // --- 原 v5 今日 / 节律 / 观测 / 问 AI ---
        case ("GET", "/v1/rhythm"): o = rhythm()
        case ("GET", "/v1/insights"): o = ["insights": insights, "at": nowMs() - 3_600_000, "busy": false]
        case ("GET", "/v1/sparks"):
            let view = path.contains("view=saved") ? "saved" : path.contains("view=filtered") ? "filtered" : "recent"
            let list = view == "saved" ? sparks.filter { $0["saved"] as? Bool == true } : view == "filtered" ? rescue : sparks
            o = ["view": view, "ttl_h": 48, "sparks": list, "counts": ["recent": sparks.count, "saved": sparks.filter { $0["saved"] as? Bool == true }.count, "filtered": rescue.count]]
        case ("GET", "/v1/observability/today"): o = observability()
        case ("GET", "/v1/marks"):
            o = ["date": dayKey(0), "marks": [
                ["t": at(9, 30), "scene": "会议室", "a": at(9, 30), "doing": "Q4 硬件续航方案评审"],
                ["t": at(12, 10), "scene": "西岸咖啡馆", "a": at(12, 10), "doing": "和林航 1对1 排雷"],
            ]]
        case ("GET", "/v1/prefs/focus"): o = focus
        case ("PUT", "/v1/prefs/focus"): o = focus.merging(json) { $1 }
        case ("POST", "/v1/ask"):
            o = [
                "q": json["q"] ?? "",
                "answer": "这两天你和团队的核心共识非常明确：先把待机拉到 32 小时以上（40ms 蓝牙合包已实测降耗 28%）[1]，同时面对节前模具排期压力，先发冻结外框 STEP 给工厂排期，内部卡扣周四补最终公差 [2]。",
                "quotes": [
                    ["n": 1, "id": 1, "t": at(9, 48), "when": "今天 09:48", "who": "林航", "text": "蓝牙发包间隔从 20ms 调到 40ms 合并发送后，实测平均电流降了 28%，丢包率还是 0。"],
                    ["n": 2, "id": 2, "t": at(14, 49), "when": "今天 14:49", "who": "我", "text": "今天下班前我先发一版冻结外框的 STEP 给厂里排期，内部卡扣周四补最终公差。"],
                ],
                "spark": "先冻结 95% 外框解锁排期，再用 40ms 合包稳住 32h 续航",
            ]
        case ("POST", _): o = ["ok": true]
        default: o = nil
        }
        return o.flatMap { try? JSONSerialization.data(withJSONObject: $0) }
    }

    // MARK: - Molo 2.0 演示接口实现

    private static func moloReviewsList() -> [String: Any] {
        lock.lock()
        let inboxCnt = playbookCards.filter { ($0["status"] as? String) == "pending" }.count
        let td0 = todosByDate[dayKey(0)] ?? []
        let td1 = todosByDate[dayKey(-1)] ?? []
        lock.unlock()
        let reviews: [[String: Any]] = [
            [
                "date": dayKey(0),
                "work_status": "done",
                "evening_status": "done",
                "has_gemini": true,
                "synced_todos": td0.filter { ($0["status"] as? String) == "synced" }.count,
                "candidate_todos": td0.filter { ($0["status"] as? String) == "candidate" }.count,
                "pending_inbox": inboxCnt,
            ],
            [
                "date": dayKey(-1),
                "work_status": "done",
                "evening_status": "done",
                "has_gemini": true,
                "synced_todos": td1.filter { ($0["status"] as? String) == "synced" }.count,
                "candidate_todos": td1.filter { ($0["status"] as? String) == "candidate" }.count,
                "pending_inbox": 0,
            ],
            [
                "date": dayKey(-2),
                "work_status": "done",
                "evening_status": "done",
                "has_gemini": true,
                "synced_todos": 0,
                "candidate_todos": 0,
                "pending_inbox": 0,
            ],
        ]
        return [
            "ok": true,
            "reviews": reviews,
            "pending_inbox_total": inboxCnt,
            "quotas": [
                "codex": ["logical_used": 2, "logical_limit": 6, "physical_attempted": 3, "physical_limit": 30],
                "gemini": ["logical_used": 2, "logical_limit": 6, "physical_attempted": 2, "physical_limit": 30],
            ],
        ]
    }

    private static func moloReviewDetail(dateStr: String) -> [String: Any] {
        lock.lock()
        let marks = marksByDate[dateStr] ?? []
        let todos = todosByDate[dateStr] ?? []
        let personas = personasStore
        lock.unlock()

        let d0 = dayKey(0)
        let d1 = dayKey(-1)
        let d2 = dayKey(-2)

        let stages: [String: Any]
        if dateStr == d0 {
            stages = [
                "work_base": [
                    "status": "done",
                    "tail_confidence": "high",
                    "primary": [
                        "_model": "gpt-6.3-astra",
                        "headline": "锁定 32h 续航方案 A，并通过「先冻结外框先排期」化解了下午模具进度的正面冲突。",
                        "highlights": [
                            "上午 302 会议室评审定调：40ms 蓝牙合包实测降耗 28% 且零丢包，方案 A 获周明拍板。",
                            "午间西岸咖啡与林航 1对1 排雷：果断把次要灯效联动后移，保住固件通宵压测窗口。",
                            "下午面对试产排期施压，提出「先发冻结外框 STEP + 周四补卡扣公差」的折中解法，一次过关。",
                        ],
                        "tech_and_project": [
                            "硬件续航：40ms 发包合并 + 低静态电流充电芯片组合，预计稳过 32 小时目标线。",
                            "结构试产：外框 95% 尺寸已冻结，唯按键回弹手感需试打 1 件闭环验证。",
                            "关键承诺：明早 09:30 前提交方案 A 功耗曲线与风险清单。",
                        ],
                        "communication_and_org": [
                            "下午 14:49 心率升至 99 bpm 时出现短暂抢话，但 2 秒内主动致歉并切回折中方案，极大缓冲了对抗感。",
                            "会后非正式 1对1 有效挖出了工程师在正式会上没说出口的良率担忧。",
                        ],
                        "growth_insights": [
                            "当高层追进度而技术侧担心质量时，最高效的破局点往往不是「二选一硬顶」，而是「把已锁定的 80% 先行解耦释放」。",
                        ],
                    ],
                    "second_opinion": [
                        "status": "done",
                        "_model": "gemini-4-neon-high",
                        "blind_spots": [
                            "向周明承诺「明早 09:30 前交风险清单」时，未把试产厂反馈外框排期的依赖时间显式写进去，若厂里回复慢可能挤压你明早节奏。",
                            "把灯效联动延后的决定目前只在你和林航 1对1 里口头对齐，建议在项目群里留一行书面同步，避免产品侧误解。",
                        ],
                        "better_phrasings": [
                            [
                                "original": "抱歉我刚才急了打断您——您说得对，今天下班前我先发一版冻结外框的 STEP。",
                                "suggested": "周总您提醒得对，保节前试产是第一优先。我们把已锁 95% 的外框今晚先发厂排期，内部卡扣周四补最终公差，这样既不耽误开模也保手感。",
                                "why": "先对齐共同目标「保节前试产」，再给分步动作，既不卑微又能把主导权稳稳抓在手里。",
                            ],
                        ],
                        "long_term_takeaway": "你已经具备很强的技术判断与现场补救能力；下一步把「口头 1对1 共识 → 一句话书面闭环」变成习惯，能减少 70% 的跨组信息漏损。",
                    ],
                ],
                "evening_base": [
                    "status": "done",
                    "tail_confidence": "high",
                    "primary": [
                        "_model": "gpt-6.3-astra",
                        "life_headline": "傍晚 38 分钟滨江快走成功清空白天高压，和苏晚松弛定下川西「留白式」旅行节奏。",
                        "work_supplement": [
                            "晚间已标过滤 21:15–21:45 刷视频时段，无新增工作待办。",
                        ],
                        "relationship_coach": [
                            [
                                "scene": "滨江步道晚饭后散步 · 聊白天消息简短与下月旅行",
                                "quote": "你今天下午是不是又开会开得脑壳疼？看你回消息都特别简短。",
                                "needs": "苏晚并非责怪回复短，而是在关心你的压力状态并确认彼此联结；你希望下班后有松弛感且不被催促。",
                                "better_phrasing": "谢谢你一眼看出来，今天下午评审确实有点耗电，刚走这二十分钟已经缓过来啦，咱们慢慢聊川西。",
                            ],
                        ],
                        "social_playbook": [
                            "主动坦白「下午差点抢话但稳住了」，展现了真实脆弱面，反而让亲密沟通更顺畅自然。",
                        ],
                        "growth_insights": [
                            "生理数据印证：傍晚快走后 HRV 从 41ms 回升到 69ms，运动是最稳妥的情绪切换仪式。",
                        ],
                    ],
                    "second_opinion": [
                        "status": "done",
                        "_model": "gemini-4-neon-high",
                        "blind_spots": [
                            "约定明天对齐年假排期时可以顺手定个回话时间（如明晚饭前），让苏晚对旅行订票更有确定感。",
                        ],
                        "better_phrasings": [
                            [
                                "original": "听你的，这次不搞特种兵行程，我明天把休假排期先和团队对齐一下。",
                                "suggested": "我也正想在湖边发呆一天！明天下午我和周总把年假敲定，明晚回来咱俩就把机票和湖边民宿先订了。",
                                "why": "给出具体兑现节点，把好意变成可感知的行动推进。",
                            ],
                        ],
                        "long_term_takeaway": "高压工作日后，用「运动 30 分钟 + 一句透明状态同步」做工作与生活的物理隔离，能长期保护亲密关系质量。",
                    ],
                ],
            ]
        } else if dateStr == d1 {
            stages = [
                "work_base": [
                    "status": "done",
                    "tail_confidence": "high",
                    "primary": [
                        "_model": "gpt-6.3-astra",
                        "headline": "实验楼完成第一轮功耗摸底，拿到 40ms 合包降耗 28% 的关键证据。",
                        "highlights": [
                            "对比 20ms 与 40ms 蓝牙发包电流波形，验证丢包率仍为 0。",
                            "与林航提前梳理出次日评审最可能被追问的 3 个功耗细节。",
                        ],
                        "tech_and_project": [
                            "确认休眠唤醒尖峰占总耗电 19%，成为下一阶段优化切入点。",
                        ],
                        "communication_and_org": [
                            "用实测波形图对齐研发共识，比纯口头争论效率高出数倍。",
                        ],
                        "growth_insights": [
                            "重大评审前一天拿出一份硬实测对比表，是赢得技术话语权的最短路径。",
                        ],
                    ],
                    "second_opinion": [
                        "status": "done",
                        "_model": "gemini-4-neon-high",
                        "blind_spots": ["实验记录建议同步标明环境温度与电池电量区间，方便后续复现。"],
                        "better_phrasings": [],
                        "long_term_takeaway": "把实验数据可视化成一页结论图，既服务研发也直接服务高层决策。",
                    ],
                ],
                "evening_base": [
                    "status": "done",
                    "tail_confidence": "high",
                    "primary": [
                        "_model": "gpt-6.3-astra",
                        "life_headline": "晚间节奏平稳，23:42 准点入睡保障了次日 7 小时以上高质量睡眠。",
                        "social_playbook": ["主动夸奖苏晚整理的旅行攻略，正向反馈清晰具体。"],
                        "growth_insights": ["早睡 30 分钟对次日上午心率基线与专注力提升立竿见影。"],
                    ],
                    "second_opinion": [
                        "status": "done",
                        "_model": "gemini-4-neon-high",
                        "blind_spots": [],
                        "better_phrasings": [],
                        "long_term_takeaway": "守住 23:45 入睡线是最被低估的高效能习惯。",
                    ],
                ],
            ]
        } else if dateStr == d2 {
            stages = [
                "work_base": [
                    "status": "done",
                    "tail_confidence": "high",
                    "primary": [
                        "_model": "gpt-6.3-astra",
                        "headline": "拜访结构件试产厂，锁定哑光表面样板与按键公差验收底线。",
                        "highlights": [
                            "带着对比样品与工厂技术负责人直接对齐公差标准，省去两轮来回打样。",
                        ],
                        "tech_and_project": [
                            "明确按键触发行程 0.6±0.1mm 与 B2 粗纹哑光表面验收基准。",
                        ],
                        "communication_and_org": [
                            "开场先展示己方已完成的对比测试，迅速赢得外部工程师尊重。",
                        ],
                        "growth_insights": [
                            "对外协把定性需求翻译成数字和样板，是最省心的风险前置。",
                        ],
                    ],
                    "second_opinion": [
                        "status": "done",
                        "_model": "gemini-4-neon-high",
                        "blind_spots": ["口头约定的公差需在 24 小时内邮件确认，避免换班次漏传。"],
                        "better_phrasings": [],
                        "long_term_takeaway": "带作业去请教专家，永远比空手提问收获更深。",
                    ],
                ],
                "evening_base": [
                    "status": "done",
                    "tail_confidence": "high",
                    "primary": [
                        "_model": "gpt-6.3-astra",
                        "life_headline": "外勤返程较晚，简单居家休息，情绪平和。",
                        "growth_insights": ["外勤奔波日主动给晚间留白，避免把疲惫带入争执。"],
                    ],
                    "second_opinion": [
                        "status": "done",
                        "_model": "gemini-4-neon-high",
                        "blind_spots": [],
                        "better_phrasings": [],
                        "long_term_takeaway": "学会给高消耗日留白，本身就是长期主义。",
                    ],
                ],
            ]
        } else {
            stages = [
                "work_base": ["status": "pending"],
                "evening_base": ["status": "pending"],
            ]
        }

        return [
            "ok": true,
            "date": dateStr,
            "stages": stages,
            "todos": todos,
            "context_marks": marks,
            "speaker_personas": personas,
        ]
    }

    private static func moloPlaybooksResp() -> [String: Any] {
        lock.lock()
        let cards = playbookCards
        lock.unlock()
        let work = cards.filter { ($0["display_category"] as? String) == "work" && ($0["status"] as? String) != "pending" }
        let social = cards.filter { ($0["display_category"] as? String) == "social" && ($0["status"] as? String) != "pending" }
        let rel = cards.filter { ($0["display_category"] as? String) == "relationship" && ($0["status"] as? String) != "pending" }
        let inbox = cards.filter { ($0["status"] as? String) == "pending" }
        return [
            "ok": true,
            "playbooks": [
                "work": work,
                "social": social,
                "relationship": rel,
                "relationship_inbox": inbox,
            ],
        ]
    }

    private static func applyDemoTodoAction(_ json: [String: Any]) -> [String: Any] {
        let tid = (json["todo_id"] as? String) ?? ""
        let act = (json["action"] as? String) ?? ""
        lock.lock()
        for (d, var list) in todosByDate {
            if let idx = list.firstIndex(where: { ($0["todo_id"] as? String) == tid }) {
                var item = list[idx]
                item["status"] = (act == "promote") ? "synced" : "revoked"
                item["version"] = ((item["version"] as? Int) ?? 1) + 1
                list[idx] = item
                todosByDate[d] = list
                break
            }
        }
        lock.unlock()
        let msg = act == "promote" ? "演示模式：已模拟加入提醒" : "演示模式：已模拟撤销提醒"
        return ["ok": true, "message": msg]
    }

    private static func applyDemoPlaybookAction(_ json: [String: Any]) -> [String: Any] {
        let cid = (json["card_id"] as? String) ?? ""
        let act = (json["action"] as? String) ?? ""
        lock.lock()
        if let idx = playbookCards.firstIndex(where: { ($0["card_id"] as? String) == cid }) {
            if act == "delete" {
                playbookCards.remove(at: idx)
            } else {
                var card = playbookCards[idx]
                if act == "approve" { card["status"] = "approved" }
                if act == "edit", let edits = json["edits"] as? [String: Any] {
                    for (k, v) in edits { card[k] = v }
                }
                card["version"] = ((card["version"] as? Int) ?? 1) + 1
                playbookCards[idx] = card
            }
        }
        lock.unlock()
        return ["ok": true, "message": "演示模式：经验卡片已更新"]
    }

    private static func createDemoPlaybookCard(_ json: [String: Any]) -> [String: Any] {
        let cat = (json["display_category"] as? String) ?? "work"
        let topic = ((json["topic"] as? String) ?? "工作推进").trimmingCharacters(in: .whitespacesAndNewlines)
        let rule = ((json["actionable_rule"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let insight = ((json["insight"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        var title = ((json["title"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if title.isEmpty {
            let seed = rule.isEmpty ? insight : rule
            title = String(seed.prefix(24))
        }
        let cid = "demo-mp-" + UUID().uuidString.prefix(6).lowercased()
        let card: [String: Any] = [
            "card_id": cid,
            "display_category": cat,
            "date": (json["date"] as? String) ?? dayKey(0),
            "topic": topic,
            "title": title,
            "insight": insight.isEmpty ? rule : insight,
            "actionable_rule": rule,
            "source_quote": "",
            "status": cat == "relationship" ? "approved" : "active",
            "version": 1,
            "manual_edited": 1,
            "is_principle": 1,
            "evidence_count": 1,
            "evidence": [[String: Any]](),
        ]
        lock.lock()
        playbookCards.insert(card, at: 0)
        lock.unlock()
        return ["ok": true, "mirror_synced": true, "card": card, "message": "演示模式：已存入经验库"]
    }

    private static func upsertDemoMark(_ json: [String: Any]) -> [String: Any] {
        let dateStr = (json["date"] as? String) ?? dayKey(0)
        let mid = (json["mark_id"] as? String) ?? ("demo-mk-" + UUID().uuidString.prefix(6).lowercased())
        var mk: [String: Any] = [
            "mark_id": mid,
            "date": dateStr,
            "start_ms": (json["start_ms"] as? Int) ?? nowMs(),
            "tag": (json["tag"] as? String) ?? "custom",
            "location": (json["location"] as? String) ?? "",
            "title": (json["title"] as? String) ?? "",
            "note": (json["note"] as? String) ?? "",
            "exclude_from_review": ((json["exclude_from_review"] as? Bool) == true || (json["exclude_from_review"] as? Int) == 1) ? 1 : 0,
            "source": "ios",
        ]
        if let e = json["end_ms"] as? Int { mk["end_ms"] = e }
        lock.lock()
        for (d, existing) in marksByDate where d != dateStr {
            let filtered = existing.filter { ($0["mark_id"] as? String) != mid }
            if filtered.count != existing.count { marksByDate[d] = filtered }
        }
        var list = marksByDate[dateStr] ?? []
        if let idx = list.firstIndex(where: { ($0["mark_id"] as? String) == mid }) {
            list[idx] = mk
        } else {
            list.append(mk)
        }
        list.sort { (($0["start_ms"] as? Int) ?? 0) < (($1["start_ms"] as? Int) ?? 0) }
        marksByDate[dateStr] = list
        lock.unlock()
        return ["ok": true, "mark": mk]
    }

    private static func deleteDemoMark(_ json: [String: Any]) -> [String: Any] {
        let mid = (json["mark_id"] as? String) ?? ""
        lock.lock()
        for (d, list) in marksByDate {
            marksByDate[d] = list.filter { ($0["mark_id"] as? String) != mid }
        }
        lock.unlock()
        return ["ok": true]
    }

    private static func generateDemoPeriodic(_ json: [String: Any]) -> [String: Any] {
        let pt = (json["period_type"] as? String) ?? "weekly"
        let cal = Calendar.current
        if pt == "custom" {
            let s = (json["start_date"] as? String) ?? dayKey(-1)
            let e = (json["end_date"] as? String) ?? dayKey(0)
            let topic = ((json["focus_topic"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            let pk = "custom:\(s)_to_\(e)_" + UUID().uuidString.prefix(4).lowercased()
            let title = topic.isEmpty ? "\(s) ~ \(e) 专项区间复盘" : "\(topic)（专项复盘）"
            let item: [String: Any] = [
                "period_key": pk,
                "period_type": "custom",
                "start_date": s,
                "end_date": e,
                "status": "done",
                "provider": "codex",
                "model": "gpt-6.3-astra",
                "summary": [
                    "title": title,
                    "focus_topic": topic,
                    "headline": "演示模式已按 \(s) 至 \(e) 的每日复盘与场景标记，自动提炼出这段时间的主线脉络与行动抓手。",
                    "work_summary": [
                        "聚焦主线推进清晰，关键评审结论均落到可验证的实测指标与明确时间节点。",
                        "通过会后 1对1 提前排雷，避免了核心测试周期被压缩的风险。",
                    ],
                    "life_and_social": [
                        "高强度集中推进期间，傍晚快走与睡前坦诚沟通有效稳住了身心节奏。",
                    ],
                    "recurring_patterns": [
                        "集中攻坚的第 2 天下午最易出现心率冲高与语气偏急，需提前设缓冲提醒。",
                    ],
                    "growth_wins": [
                        "善用场景标记勾勒关键会议与过滤噪音，跨天专项复盘精准度大幅提升。",
                    ],
                    "next_period_focus": [
                        "按约定时间点闭环遗留待办，并把本次验证有效的协作方式固化进经验库。",
                    ],
                ],
            ]
            lock.lock()
            periodicStore.insert(item, at: 0)
            lock.unlock()
            return ["ok": true, "message": "演示模式：已生成自定义专项复盘"]
        }

        let refStr = (json["date"] as? String) ?? dayKey(0)
        let refDate = MoloMeta.date(from: refStr)
        let yr = cal.component(.year, from: refDate)
        let mo = cal.component(.month, from: refDate)
        let wk = cal.component(.weekOfYear, from: refDate)
        let pk: String
        let startD: String
        let endD: String
        let titleText: String
        let hl: String
        if pt == "yearly" {
            pk = String(format: "yearly:%04d", yr)
            startD = String(format: "%04d-01-01", yr)
            endD = String(format: "%04d-12-31", yr)
            titleText = "\(yr) 年度个人成长与项目总复盘"
            hl = "演示模式已基于 \(yr) 全年复盘与经验库沉淀，生成年度战略主线与明年抓手。"
        } else if pt == "monthly" {
            pk = String(format: "monthly:%04d-%02d", yr, mo)
            startD = String(format: "%04d-%02d-01", yr, mo)
            endD = refStr
            titleText = ""
            hl = "演示模式已聚合 \(String(format: "%04d-%02d", yr, mo)) 月内周报与每日复盘，提炼本月节奏与核心沉淀。"
        } else {
            pk = String(format: "weekly:%04d-W%02d", yr, wk)
            startD = dayKey(-4)
            endD = refStr
            titleText = ""
            hl = "演示模式已汇总 \(pk) 周内工作推进、心率节律与生活观察。"
        }
        let item: [String: Any] = [
            "period_key": pk,
            "period_type": pt,
            "start_date": startD,
            "end_date": endD,
            "status": "done",
            "provider": "codex",
            "model": "gpt-6.3-astra",
            "summary": [
                "title": titleText,
                "focus_topic": "",
                "headline": hl,
                "work_summary": ["核心目标推进清晰，关键评审用实测数据与分阶段方案解耦排期风险。"],
                "life_and_social": ["保持运动恢复与坦诚状态同步，工作生活边界稳定。"],
                "recurring_patterns": ["下午高压评审前提前写 1 句备忘可显著降低情绪波动。"],
                "growth_wins": ["将隐性对话经验沉淀为结构化卡片，复利效应持续显现。"],
                "next_period_focus": ["紧盯下一阶段核心验收指标，同时守住 7 小时睡眠底线。"],
            ],
        ]
        lock.lock()
        if let idx = periodicStore.firstIndex(where: { ($0["period_key"] as? String) == pk }) {
            periodicStore[idx] = item
        } else {
            periodicStore.insert(item, at: 0)
        }
        lock.unlock()
        return ["ok": true, "message": "演示模式：已生成周期复盘"]
    }

    private static func deleteDemoPeriodic(_ json: [String: Any]) -> [String: Any] {
        let pk = (json["period_key"] as? String) ?? ""
        lock.lock()
        periodicStore.removeAll { ($0["period_key"] as? String) == pk }
        lock.unlock()
        return ["ok": true, "deleted": true]
    }

    private static func demoMirrorsResponse() -> [String: Any] {
        let demoPortrait: [String: Any] = [
            "rhythm_tag": "稳步收口",
            "rhythm_note": "这段时间重心集中在核心方案收敛，整体节奏偏务实克制。",
            "one_liner": "你习惯在动手前先把边界和验收标准对齐，遇到模糊事项会主动拆成可落地的步骤；在亲密关系里，有时会下意识先给方案再顾及情绪。",
            "sections": [
                ["key": "care", "title": "你最近真正在意什么", "body": "这期间你把大部分心力都放在把复杂方案真正收口上，对空泛讨论容忍度偏低；一旦判断某个方向核心场景不成立，止损相当果断。"],
                ["key": "relate", "title": "你如何与人相处", "body": "在工作里你表达直接、边界感清晰，习惯先把前提条件讲透；面对亲近的人语气明显放松，但遇到分歧仍倾向先讲道理。"],
                ["key": "tension", "title": "你内心的拉扯与反差", "body": "嘴上常提醒自己少折腾新工具，但真碰到能解决实际痛点的方案还是会钻到底；答应别人的事收口很快，答应自己的休息安排则更容易往后延。"],
                ["key": "shift", "title": "正在松动的习惯与一面镜子", "body": "这几周你已经开始在接新任务前主动确认截止时间；值得留心的是，对方抱怨琐事时不妨先停几秒接住情绪，再一起商量做法。"],
            ],
            "evidences": [
                ["section": "care", "date": dayKey(-1), "fact": "评估某工具核心场景不成立后当场决定暂停折腾", "counter": ""],
                ["section": "relate", "date": dayKey(-2), "fact": "跨组对齐时先复述对方顾虑，再把交付拆成两步", "counter": "居家对话里先提了整理建议，略过了陪伴需求"],
            ],
            "share_summary": "务实导向、重视边界与落地，偏好清晰直接的沟通方式；遇到复杂问题习惯拆步推进并快速止损无效折腾，在私人关系中正在练习先共情再给方案。",
        ]
        let altPortrait: [String: Any] = [
            "rhythm_tag": "探索转向",
            "rhythm_note": "在持续交付的同时，也在快速筛选更顺手的工作与生活方式。",
            "one_liner": "（Gemini 另一视角）你对效率与真实反馈极其敏感，愿意为长期顺手投入前期打磨，但有时会因为想一次做到位而给自己叠加隐性压力。",
            "sections": [
                ["key": "care", "title": "你最近真正在意什么", "body": "你最看重的是「真能用得上」而不是形式完整，遇到好工具愿意深挖，遇到伪需求也能迅速放弃。"],
                ["key": "relate", "title": "你如何与人相处", "body": "你在熟悉的环境里松弛直接，对外协作则格外在意承诺是否清晰，避免事后扯皮。"],
                ["key": "tension", "title": "你内心的拉扯与反差", "body": "一边想把生活做减法，一边又很难放过顺手优化的细节，这种拉扯其实是你持续进化的来源。"],
                ["key": "shift", "title": "正在松动的习惯与一面镜子", "body": "你开始有意识地区分“必须今天收口”和“可以放一放”，这是节奏变稳的好信号。"],
            ],
            "evidences": [
                ["section": "tension", "date": dayKey(-1), "fact": "嘴上说先休息，实际又顺手排查完一个边界细节", "counter": "对确认无效的方向果断停止投入"],
            ],
            "share_summary": "对实际效用敏感、偏好减法与清晰边界，擅长把复杂问题拆解落地，习惯用持续迭代打磨日常工具与协作节奏。",
        ]
        let snap: [String: Any] = [
            "mirror_key": "snapshot:latest",
            "kind": "snapshot",
            "month_key": "",
            "start_date": dayKey(-29),
            "end_date": dayKey(-1),
            "active_days": 13,
            "status": "done",
            "provider": "codex",
            "model": "gpt-6.3-astra",
            "metrics": [
                "work_ratio_pct": 46,
                "avg_daily_speech_min": 58.5,
                "weekly_explicit_todos": 6.4,
                "explicit_todos_count": 12,
                "speech_days": 13,
                "active_days": 13,
                "deltas": [:] as [String: Any],
            ],
            "portrait": demoPortrait,
            "alt_provider": "gemini",
            "alt_model": "gemini-4-neon-high",
            "alt_portrait": altPortrait,
            "updated_ms": nowMs(),
        ]
        return [
            "ok": true,
            "readiness": [
                "active_days_30d": 13,
                "snapshot_start_date": dayKey(-29),
                "snapshot_end_date": dayKey(-1),
                "min_snapshot_days": 7,
                "can_generate_snapshot": true,
                "prev_month_key": String(dayKey(-31).prefix(7)),
                "prev_month_active_days": 11,
                "has_prev_monthly": false,
                "min_monthly_manual_days": 15,
                "min_monthly_auto_days": 20,
                "can_generate_prev_monthly": false,
                "current_month_key": String(dayKey(0).prefix(7)),
                "current_month_active_days": 2,
            ],
            "snapshot": snap,
            "monthly": [] as [[String: Any]],
        ]
    }

    // MARK: - 演示模式的「今日」叙事场景与单段详情（含心率、HRV、睡眠、运动）

    static var dayAI: DayAI {
        DayAI(
            headline: "昨晚深睡充足，上午锁定 32h 续航方案；下午跨组评审心率冲高但 2 秒稳住控场，傍晚滨江快走把 HRV 拉回高位。",
            highlights: [
                "40ms 蓝牙合包降耗 28% 零丢包，方案 A 正式拍板",
                "午间 1对1 排雷：后移灯效联动，保住固件通宵压测",
                "下午评审折中破局：今晚先发冻结外框 STEP 解锁排期",
            ],
            tip: "高压评审被追问进度时，先复述对方最关心的共同目标，再给分步折中方案。"
        )
    }

    /// base：那一天零点的毫秒数。
    static func scenes(day base: Double) -> [SceneData] {
        func m(_ h: Int, _ min: Int) -> Int { Int(base) + (h * 60 + min) * 60_000 }
        func sc(
            _ a: Int, _ b: Int, _ scene: String, place: String? = nil, mode: String? = nil,
            doing: String, gist: String, quote: (String, String)? = nil,
            good: String? = nil, improve: String? = nil, stress: Int, sparks: Int = 0
        ) -> [String: Any] {
            var v5: [String: Any] = ["stress": stress, "sparks": sparks]
            if let q = quote { v5["quote"] = ["who": q.0, "text": q.1] }
            if let good { v5["good"] = good }
            if let improve { v5["improve"] = improve }
            var o: [String: Any] = [
                "a": a, "b": b, "scene": scene, "source": "auto", "trust": "full",
                "judge": ["doing": doing], "summ": ["title": doing, "gist": gist],
                "cov": ["audio": 0.96, "hr": 0.99, "phone": 1.0], "v5": v5,
            ]
            if let place { o["place"] = place }
            if let mode { o["mode"] = mode }
            return o
        }
        let list: [[String: Any]] = [
            sc(
                m(0, 0), m(7, 6), "睡觉", place: "青禾居",
                doing: "夜间睡眠 · 7 小时 08 分",
                gist: "入睡 23:42、醒来 07:06，深睡 94 分钟（22%）、核心 228 分钟、REM 106 分钟，比平时多睡 22 分钟。",
                stress: 5
            ),
            sc(
                m(7, 30), m(8, 15), "在家", place: "青禾居",
                doing: "出门前和苏晚聊晚饭与下月旅行",
                gist: "提醒带冲锋衣，约定晚饭炖排骨莲藕汤，晚上散步再一起对川西旅行日期。",
                quote: ("me", "行，今晚八点咱们沿滨江步道边走边定。"),
                stress: 12
            ),
            sc(
                m(9, 30), m(10, 45), "开会", place: "云栖研发园 B 座",
                doing: "Q4 硬件续航方案评审",
                gist: "40ms 蓝牙合包降耗 28% 且零丢包，周明拍板走方案 A；明确明早 09:30 前提交实测功耗曲线与风险清单。",
                quote: ("me", "明天上午九点半前我把实测数据和风险清单打包发您。"),
                good: "带着对比实验数据上会，75 分钟直接锁定主路线。",
                stress: 34, sparks: 2
            ),
            sc(
                m(12, 10), m(13, 15), "吃饭", place: "西岸咖啡馆",
                doing: "和林航 1对1 咖啡聊低功耗与压测",
                gist: "听出工程师对测试周期紧张的真实担忧，果断决定先保核心续航与稳定性，次要灯效联动延后。",
                quote: ("me", "要不咱们先保核心续航和蓝牙稳定性，把次要灯效联动挪到下一个小版本？"),
                good: "会后及时 1对1 排雷，保住了通宵压测质量窗口。",
                stress: 18, sparks: 2
            ),
            sc(
                m(14, 0), m(15, 10), "开会", place: "云栖研发园 B 座",
                doing: "模具与试产排期跨组对齐（压力峰值）",
                gist: "面对节前试产施压，一度语气偏急险些抢话（心率冲到 99 bpm），2 秒内稳住并提出「先发冻结外框 STEP + 周四补卡扣公差」，成功过关。",
                quote: ("me", "今天下班前我先发一版冻结外框的 STEP 给厂里排期，内部卡扣周四补最终公差。"),
                good: "用分阶段解耦方案把死局盘活，守住质量又给了排期确定性。",
                improve: "被追进度时心率迅速飙升险些打断对方，下次先停 2 秒复述共同目标。",
                stress: 72, sparks: 1
            ),
            sc(
                m(19, 15), m(20, 20), "运动", place: "滨江步道", mode: "walking",
                doing: "傍晚快走 3.1km · 与苏晚散步复盘",
                gist: "坦诚聊起下午高压评审差点抢话的小插曲，同时定下川西旅行「不赶路、留一天湖边放空」的松弛节奏。",
                quote: ("me", "听你的，这次不搞特种兵行程，我明天把休假排期先和团队对齐一下。"),
                good: "当天情绪当天清空，HRV 从 41ms 恢复至 69ms。",
                stress: 16, sparks: 1
            ),
        ]
        guard let d = try? JSONSerialization.data(withJSONObject: list) else { return [] }
        return (try? JSONDecoder().decode([SceneData].self, from: d)) ?? []
    }

    private static func sceneDetail(dateStr: String, a: Int) -> [String: Any] {
        let baseDate = MoloMeta.date(from: dateStr)
        let baseMs = Calendar.current.startOfDay(for: baseDate).timeIntervalSince1970 * 1000
        let all = scenes(day: baseMs)
        let picked = all.first { $0.a == a } ?? all.first
        let sa = picked?.a ?? a
        let sb = picked?.b ?? (a + 3_600_000)
        let title = picked?.summ?.title ?? picked?.judge?.doing ?? "场景详情"
        let isSleep = (picked?.scene == "睡觉")
        let isWalk = (picked?.scene == "运动")
        let isPeak = (picked?.v5?.stress ?? 0) >= 60

        let hrPts: [[Double]] = {
            var arr: [[Double]] = []
            let steps = 10
            let span = max(60_000, sb - sa)
            for i in 0...steps {
                let frac = Double(i) / Double(steps)
                let t = Double(sa) + Double(span) * frac
                let bpm: Double
                if isSleep { bpm = 54 + sin(frac * 6) * 3 }
                else if isPeak { bpm = 76 + sin(frac * 3.14) * 23 }
                else if isWalk { bpm = 82 + sin(frac * 3.14) * 16 }
                else { bpm = 66 + sin(frac * 4) * 6 }
                arr.append([t, bpm.rounded()])
            }
            return arr
        }()
        let bpms = hrPts.map { Int($0[1]) }
        let hrvList: [[Any]] = isSleep
            ? [["02:30", 74], ["05:40", 79]]
            : (isPeak ? [["14:15", 48], ["14:48", 41]] : (isWalk ? [["19:25", 58], ["20:08", 69]] : [["10:10", 64]]))

        var signals: [String: Any] = [
            "talk": ["n": isSleep ? 0 : 6, "unclear": 0, "min": isSleep ? 0 : 28, "share": isSleep ? [:] : ["我": 52, "对方": 48]],
            "hr": [
                "pts": hrPts,
                "avg": bpms.reduce(0, +) / max(1, bpms.count),
                "min": bpms.min() ?? 60,
                "max": bpms.max() ?? 78,
                "high": isPeak ? [[clock(sa + 2_400_000), 99]] : [],
            ],
            "hrv": hrvList,
            "base_hr": 61,
            "move": isWalk ? ["walking": 38] : ["stationary": 55],
            "km": isWalk ? 3.1 : 0.2,
            "places": [[picked?.place ?? "云栖研发园 B 座", clock(sa)]],
            "route": [],
            "noise": ["avg": isSleep ? 32.0 : (isPeak ? 64.0 : 51.0), "max": isPeak ? 76.0 : 62.0],
            "sun_min": isWalk ? 24 : 0,
        ]
        if isSleep {
            signals["sleep"] = [[
                "from": "23:42", "to": "07:06", "asleep_min": 428,
                "stages": ["deep": 94, "core": 228, "rem": 106, "awake": 16], "wake_n": 1,
            ]]
        }
        if isWalk {
            signals["workout"] = [[
                "name": "户外快走", "from": "19:15", "to": "19:53", "min": 38, "kcal": 195, "km": 3.1,
            ]]
        }
        if !isSleep && !isWalk {
            signals["cal"] = [["title": title, "from": clock(sa), "to": clock(sb), "people": 3, "place": picked?.place ?? "会议室"]]
        }

        return [
            "a": sa,
            "b": sb,
            "title": title,
            "place": picked?.place ?? "",
            "signals": signals,
            "judge": ["doing": title, "why": ["结合音频声纹、场景标记、心率变异性（HRV）与 Apple Watch 体征综合判断"], "sure": "high"],
            "summ": [
                "title": title,
                "gist": picked?.summ?.gist ?? "",
                "points": [picked?.v5?.good, picked?.v5?.improve].compactMap { $0 },
            ],
            "cov": ["audio": 0.96, "hr": 0.99, "phone": 1.0],
            "trust": "full",
        ]
    }

    private static func rhythm() -> [String: Any] {
        let d = Demo.day(for: Date())
        let base = 61.0
        let x0 = at(8, 0), x1 = at(20, 0)
        var pts: [[String: Any]] = []
        let hr = d?.hr ?? []
        for k in 0..<24 {
            let a = x0 + k * 1_800_000, b = a + 1_800_000
            let vs = hr.filter { $0.t >= a && $0.t < b }.map(\.bpm)
            pts.append(["t": a, "v": vs.isEmpty ? NSNull() : (vs.reduce(0, +) / Double(vs.count) - base) as Any])
        }
        let nodes: [[String: Any]] = [
            ["kind": "focus", "a": at(9, 30), "b": at(10, 45), "t": at(10, 0), "label": "Q4 续航方案评审 · 清晰控场", "stress": 34, "metric": "心率 74 · HRV 64ms"],
            ["kind": "social", "a": at(12, 10), "b": at(13, 15), "t": at(12, 40), "label": "西岸咖啡 1对1 排雷 · 放松坦诚", "stress": 18, "metric": "心率 69 · ✦ 2 沉淀"],
            ["kind": "peak", "a": at(14, 0), "b": at(15, 10), "t": at(14, 49), "label": "试产排期跨组对齐 · 压力峰值", "stress": 72, "metric": "心率 99 · HRV 41ms"],
        ]
        let windows: [[String: Any]] = [
            ["id": "am", "label": "上午", "from": "09:00", "to": "12:00", "days": 14, "pct": 90, "hr_delta": 3],
            ["id": "md", "label": "午间", "from": "12:00", "to": "14:00", "days": 14, "pct": 72, "hr_delta": 7],
            ["id": "pm", "label": "下午", "from": "14:00", "to": "18:00", "days": 14, "pct": 54, "hr_delta": 16],
            ["id": "ev", "label": "晚间", "from": "18:00", "to": "22:00", "days": 13, "pct": 82, "hr_delta": 5],
        ]
        return [
            "date": dayKey(0), "days": 14, "windows": windows,
            "today": ["from": x0, "to": x1, "now": min(nowMs(), x1), "mode": "hr", "base_hr": Int(base), "pts": pts, "nodes": nodes, "marks": [at(9, 30), at(12, 10)]],
        ]
    }

    static let insights: [[String: Any]] = [
        [
            "id": 1, "tag": "规律", "span": "近 14 天跨天发现",
            "short": "下午施压评审最易心率冲高，停 2 秒再回应最有效",
            "title": "上午技术评审条理最稳，14:00 后跨组追进度最易触发心率冲高（>95 bpm）",
            "sub": "近两周 3 次 HRV 骤降均发生在下午排期会",
            "evidence": [
                "今天 14:49 试产排期对齐 · 心率 99、HRV 41ms，2 秒内稳住并给出折中方案",
                "对比 · 今天 09:48 Q4 续航评审 · 心率稳在 74、HRV 64ms",
            ],
            "tip": "下午重要评审前先在心里过一遍「共同目标 + 折中解耦方案」，能明显稳住心率。",
            "can_done": false,
        ],
    ]

    static let sparks: [[String: Any]] = [
        [
            "id": 11, "created_ms": nowMs() - 4 * 3_600_000, "t_ms": at(14, 49), "dur_ms": 12000,
            "who": "me", "source": "chat", "place": "云栖研发园 B 座", "topic": "项目管理",
            "title": "用「先冻结 95% 外框」解耦模具排期与内部细节验证",
            "quote": "今天下班前我先发一版冻结外框的 STEP 给厂里排期，内部卡扣周四补最终公差。",
            "conf": 0.95, "status": "recent", "saved": true, "origin": "auto", "when": "今天 14:49",
        ],
    ]

    static let rescue: [[String: Any]] = [
        [
            "id": 21, "created_ms": nowMs() - 2 * 3_600_000, "t_ms": at(19, 45),
            "who": "me", "source": "chat", "place": "滨江步道", "topic": "生活节奏",
            "title": "川西行每天只定 1 个锚点，其余全留白",
            "quote": "这次不搞特种兵行程，留一整天在湖边发呆喝咖啡。",
            "conf": 0.62, "status": "filtered", "saved": false, "origin": "auto", "left_h": 42.0, "when": "今天 19:45",
        ],
    ]

    static let focus: [String: Any] = [
        "topics": [
            ["label": "硬件研发与项目", "on": true],
            ["label": "向上沟通与协同", "on": true],
            ["label": "亲密关系与生活", "on": true],
            ["label": "体能与睡眠恢复", "on": true],
        ],
        "insight_cap": 3, "spark_ttl_h": 48, "filter_media": true, "today_focus_only": false, "default_xray": false,
    ]

    private static func observability() -> [String: Any] {
        let a = at(7, 6), e = min(nowMs(), at(22, 10))
        return [
            "date": dayKey(0), "from": a, "to": e,
            "pending_transcribe_ms": 0,
            "coverage": ["pend": 96, "watch": 99, "phone": 100, "cal": 3],
            "lanes": ["pend": [[a, at(18, 0)], [at(18, 30), max(at(18, 40), e)]], "watch": [[a, max(a + 60_000, e)]], "phone": [[a, max(a + 60_000, e)]], "wake": a, "end": max(a + 60_000, e)],
            "cal": [
                ["a": at(9, 30), "b": at(10, 45), "title": "Q4 硬件续航方案评审"],
                ["a": at(14, 0), "b": at(15, 10), "title": "试产排期跨组对齐"],
            ],
            "gaps": [["a": at(18, 0), "b": at(18, 30), "min": 30, "why": "吊坠补电（30 分钟）", "open": false]],
            "funnel": ["recorded_ms": 11_520_000, "speech_ms": 4_320_000, "scenes": 6, "sparks": 0, "insights": 0, "noise_pct": 63],
            "rescue": rescue,
            "server": ["version": "1.4.6", "engine": "accurate", "model": "", "retain_days": 30, "asr": "Qwen3-ASR"],
        ]
    }
}
