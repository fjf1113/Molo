import Foundation

/// 演示用的一整天（开启「用演示数据」或 -demo 启动时使用，完全不连家里服务，也不落盘污染真实缓存）。
/// 全部人物（陈屿 / 周明 / 林航 / 苏晚）、地点（青禾居 / 云栖研发园 / 西岸咖啡 / 滨江步道）与对话均为纯虚构，无任何真实隐私。
enum Demo {
    private struct Raw: Decodable {
        let track: [[Double]]
        let hr: [[Double]]
    }

    private static let raw: Raw? = {
        guard let u = Bundle.main.url(forResource: "demo-day", withExtension: "json"),
              let d = try? Data(contentsOf: u) else { return nil }
        return try? JSONDecoder().decode(Raw.self, from: d)
    }()

    static func day(for date: Date) -> DayData? {
        let cal = Calendar.current
        let base = cal.startOfDay(for: date).timeIntervalSince1970 * 1000
        let ms: (Double) -> Int = { Int(base + $0 * 60_000) }
        let dateKey = MoloMeta.dateKey(date)

        // 复用 demo-day.json 里平滑的 446 个心率采样点与 218 个轨迹点（无真实地址）
        let hrRaw = raw?.hr ?? defaultHR()
        let trackRaw = raw?.track ?? []
        func trackAt(_ m: Double) -> [Double]? { trackRaw.last { $0[0] <= m } }

        let placesDef: [(Double, String)] = [
            (0, "青禾居"),
            (515, "云栖研发园 B 座"),
            (725, "西岸咖啡馆"),
            (810, "云栖研发园 B 座"),
            (1145, "滨江步道"),
            (1235, "青禾居"),
        ]
        func placeAt(_ m: Double) -> String {
            placesDef.last { $0.0 <= m }?.1 ?? "青禾居"
        }

        // 虚构一整天的对话段（与「总结」双复盘、场景标记、人物画像一一呼应）
        let segSpecs: [(a: Double, b: Double, lines: [(Double, String, String)])] = [
            (455, 488, [
                (458, "demo_partner", "今天江边风大，出门把冲锋衣带上，晚上回来炖排骨莲藕汤。"),
                (461, "me", "好，我下午五点半评审完就往回走，顺路去楼下把蓝莓和牛奶买了。"),
                (478, "demo_partner", "对了，下个月去川西的攻略我整理了一版，晚上散步再一起对对日期。"),
                (482, "me", "行，今晚八点咱们沿滨江步道边走边定。"),
            ]),
            (572, 644, [
                (575, "demo_boss", "这周二和周三咱们集中攻一下新一代硬件的续航方案，目标把待机从 18 小时拉到 32 小时以上。"),
                (588, "demo_lin", "蓝牙发包间隔从 20ms 调到 40ms 合并发送后，实测平均电流降了 28%，丢包率还是 0。"),
                (602, "me", "我把两套电池排布做了对比：方案 A 空间最稳，但充电管理芯片得换低静态电流版本。"),
                (618, "demo_boss", "很好，先把方案 A 的实测功耗曲线和物料交期拉出来，明天上午十点前发我确认。"),
                (634, "me", "明白，明天上午九点半前我把实测数据和风险清单打包发您。"),
            ]),
            (732, 795, [
                (736, "demo_lin", "刚才会上其实有点担心，如果既改天线净空又压测试周期，量产良率可能会抖。"),
                (748, "me", "你这个顾虑很关键。要不咱们先保核心续航和蓝牙稳定性，把次要灯效联动挪到下一个小版本？"),
                (764, "demo_lin", "这样节奏就顺多了，我下午就能把新固件合包发出来跑通宵压测。"),
                (782, "me", "太好了，下午四点咱们拉个 15 分钟短会过一遍压测指标。"),
            ]),
            (846, 908, [
                (850, "demo_boss", "采购那边反馈外壳模具如果这周不定稿，节前可能赶不上第一批试产。"),
                (862, "me", "我先说结论：结构尺寸已经锁了 95%，只差按键回弹手感需要试打一件验证，三天内就能定版。"),
                (876, "demo_boss", "那不能干等，能不能同步把高风险结构先让厂里开模准备，避免整体卡住？"),
                (889, "me", "抱歉我刚才急了打断您——您说得对，今天下班前我先发一版冻结外框的 STEP 给厂里排期，内部卡扣周四补最终公差。"),
                (901, "demo_boss", "这个折中方案稳妥，就按这个节奏推进。"),
            ]),
            (1162, 1218, [
                (1168, "demo_partner", "你今天下午是不是又开会开得脑壳疼？看你回消息都特别简短。"),
                (1176, "me", "确实，下午评审时一急又差点抢周总的话，好在马上意识到了，停了两秒把折中方案讲清楚。"),
                (1190, "demo_partner", "能当场稳住已经很厉害啦。对了，川西那趟我想多留一天在湖边发呆，别排太满。"),
                (1201, "me", "听你的，这次不搞特种兵行程，我明天把休假排期先和团队对齐一下。"),
            ]),
        ]

        var nextId = 1
        let segments: [Segment] = segSpecs.map { spec in
            let hs = hrRaw.filter { $0[0] >= spec.a && $0[0] <= spec.b }.map { $0[1] }
            let pt = trackAt(spec.a)
            let lines: [Line] = spec.lines.map { item in
                defer { nextId += 1 }
                return Line(id: nextId, t: ms(item.0), text: item.2, lang: "zh", who: item.1, draft: false)
            }
            let mineCount = lines.filter { $0.who == "me" }.count
            return Segment(
                start_ms: ms(spec.a),
                end_ms: ms(spec.b),
                lines: lines,
                place: placeAt(spec.a),
                hr: hs.isEmpty ? 72 : Int(hs.reduce(0, +) / Double(hs.count)),
                lat: pt?[1],
                lon: pt?[2],
                hrs: hs,
                n: lines.count,
                n_clear: lines.count,
                n_mine: mineCount,
                n_others: lines.count - mineCount,
                talk_ms: Int((spec.b - spec.a) * 32_000)
            )
        }

        let speechMin = segSpecs.reduce(0.0) { $0 + ($1.b - $1.a) }
        let hrAvg = Int(hrRaw.reduce(0.0) { $0 + $1[1] } / Double(max(1, hrRaw.count)))
        let wakeMs = ms(426) // 07:06
        let endMs = min(nowMs(), ms(1340)) // 22:20

        var out = DayData(
            date: dateKey,
            segments: segments,
            sentences: nextId - 1,
            recorded_ms: 816 * 60_000,
            speech_ms: Int(speechMin * 60_000),
            chunks: 4896,
            lost_frames: 0,
            last_ms: segments.last?.end_ms,
            places: placesDef.map { Place(t: ms($0.0), name: $0.1) },
            hr_avg: hrAvg,
            hr: hrRaw.map { HRPoint(t: ms($0[0]), bpm: $0[1]) },
            track: trackRaw.map { TrackPoint(t: ms($0[0]), lat: $0[1], lon: $0[2]) }
        )
        out.scenes = DemoV5.scenes(day: base)
        out.day_ai = DemoV5.dayAI
        out.base_hr = 61
        out.track_km = 7.4
        out.hr_n = hrRaw.count
        out.sleep = [
            SleepRun(
                a: ms(-18),  // 昨晚 23:42
                b: ms(426),  // 今早 07:06
                asleep_min: 428, // 7 小时 08 分
                stages: ["deep": 94, "core": 228, "rem": 106, "awake": 16],
                wake_n: 1,
                guess: false
            )
        ]
        out.workouts = [
            WorkRun(a: ms(1152), b: ms(1190), name: "户外快走", kcal: 195, km: 3.1)
        ]
        out.extra = DayExtra(sun_min: 42, noise: .init(avg: 54.0, max: 76.0))
        out.vs_usual = VsUsual(items: [
            "睡眠 7 小时 08 分，比平时多 22 分钟（深睡占比 22%）",
            "下午跨组评审心率峰值 99 bpm（较静息基线 +38）",
        ])
        out.lanes = Lanes(
            pend: [[ms(440), ms(1080)], [ms(1110), max(ms(1120), endMs)]],
            watch: [[ms(0), max(ms(450), endMs)]],
            phone: [[ms(0), max(ms(450), endMs)]],
            wake: wakeMs,
            end: max(ms(450), endMs)
        )
        return out
    }

    private static func defaultHR() -> [[Double]] {
        var pts: [[Double]] = []
        for m in stride(from: 0.0, through: 1320.0, by: 10.0) {
            let v: Double
            if m < 420 { v = 56 }
            else if m < 570 { v = 68 }
            else if m < 660 { v = 78 }
            else if m < 840 { v = 70 }
            else if m < 915 { v = 94 }
            else if m < 1140 { v = 72 }
            else if m < 1210 { v = 86 }
            else { v = 64 }
            pts.append([m, v])
        }
        return pts
    }
}
