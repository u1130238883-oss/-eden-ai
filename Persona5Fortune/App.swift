import SwiftUI

@main
struct HollowFortuneApp: App {
    @StateObject private var store = Store()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(store)
                .preferredColorScheme(.dark)
        }
    }
}

enum AppTab: Int, CaseIterable {
    case today, luck, chart, match, me

    var title: String {
        switch self {
        case .today: return L("今天", "Today", "Hoy", "Oggi")
        case .luck: return L("運勢", "Luck", "Suerte", "Sorte")
        case .chart: return L("命盤", "Chart", "Carta", "Carta")
        case .match: return L("合盤", "Synastry", "Sinastría", "Sinastria")
        case .me: return L("我", "Me", "Yo", "Io")
        }
    }

    var icon: String {
        switch self {
        case .today: return "sun.max.fill"
        case .luck: return "chart.line.uptrend.xyaxis"
        case .chart: return "circle.grid.3x3.fill"
        case .match: return "person.2.fill"
        case .me: return "person.crop.circle.fill"
        }
    }
}

struct RootView: View {
    @EnvironmentObject private var store: Store
    @State private var tab: AppTab = .today
    @State private var luckMode = 0
    @State private var luckYear = Today.components.year
    @State private var luckAnnualStart = Today.components.year

    var body: some View {
        ZStack {
            ZBackground()
            if store.owner == nil {
                SetupView()
            } else {
                VStack(spacing: 0) {
                    Group {
                        switch tab {
                        case .today: TodayTab()
                        case .luck: LuckTab(mode: $luckMode, year: $luckYear, annualStart: $luckAnnualStart)
                        case .chart: ChartTab()
                        case .match: MatchTab()
                        case .me: MeTab()
                        }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    TabBar(tab: $tab)
                }
            }
        }
        .id(store.lang)
        .environment(\.locale, store.lang.locale)
    }
}

struct TabBar: View {
    @Binding var tab: AppTab
    @Namespace private var ns

    var body: some View {
        HStack(spacing: 0) {
            ForEach(AppTab.allCases, id: \.self) { t in
                Button {
                    guard tab != t else { return }
                    Z.haptic(.light)
                    tab = t
                } label: {
                    VStack(spacing: 3) {
                        Image(systemName: t.icon)
                            .font(.system(size: 19, weight: .black))
                        Text(t.title)
                            .font(Z.title(11))
                            .lineLimit(1)
                            .minimumScaleFactor(0.7)
                    }
                    .foregroundColor(tab == t ? .black : Z.dim)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 8)
                    .background {
                        if tab == t {
                            RoundedRectangle(cornerRadius: 14)
                                .fill(Z.lime)
                                .padding(.horizontal, 4)
                                .matchedGeometryEffect(id: "tab", in: ns)
                        }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(t.title)
            }
        }
        .animation(.spring(response: 0.2, dampingFraction: 0.88), value: tab)
        .padding(.horizontal, 8)
        .padding(.top, 8)
        .padding(.bottom, 4)
        .background(
            Color.black
                .overlay(HazardStripes().frame(height: 4), alignment: .top)
                .ignoresSafeArea(edges: .bottom)
        )
    }
}

// MARK: - 首次設定

struct SetupView: View {
    @EnvironmentObject private var store: Store
    @State private var name = ""
    @State private var birth = Date(timeIntervalSince1970: 946_684_800)
    @FocusState private var focused: Bool

    var body: some View {
        ScrollView(showsIndicators: false) {
            VStack(alignment: .leading, spacing: 22) {
                VStack(alignment: .leading, spacing: 8) {
                    Text("WELCOME, PROXY")
                        .font(Z.mono(12))
                        .foregroundColor(Z.lime)
                    Text("Quidam")
                        .font(Z.title(44))
                        .italic()
                        .foregroundColor(Z.text)
                    HazardStripes().frame(height: 10).clipShape(Capsule())
                    Text(L("只要輸入生日，就能看日運、流月、流年與大運。",
                           "Enter your birthday to see your daily, monthly, annual and Luck Pillar readings.",
                           "Introduce tu fecha de nacimiento para ver tu lectura diaria, mensual, anual y de Pilar de Suerte.",
                           "Inserisci la tua data di nascita per vedere la lettura giornaliera, mensile, annuale e del Pilastro della Sorte."))
                        .font(Z.body(15))
                        .foregroundColor(Z.dim)
                }
                .padding(.top, 30)

                ZCard(tag: L("① 你的名字", "① Your name", "① Tu nombre", "① Il tuo nome")) {
                    TextField("", text: $name)
                        .font(Z.title(22))
                        .foregroundColor(.black)
                        .padding(12)
                        .background(RoundedRectangle(cornerRadius: 12).fill(Color.white))
                        .focused($focused)
                        .submitLabel(.done)
                        .onSubmit { focused = false }
                }

                ZCard(tag: L("② 你的生日", "② Your birthday", "② Tu fecha de nacimiento", "② La tua data di nascita"), tagColor: Z.orange, accent: Z.orange) {
                    BirthPicker(date: $birth)
                }

                Button {
                    focused = false
                    Z.success()
                    store.owner = Person(name: cleaned(name), birth: BirthDate(from: birth))
                } label: {
                    Text(L("開始  ▶", "Start  ▶", "Empezar  ▶", "Inizia  ▶"))
                }
                .buttonStyle(ZButtonStyle())

                Text(L("資料只存在這台手機，不會上傳。", "Your data stays on this device and is never uploaded.",
                   "Tus datos se quedan en este dispositivo y nunca se envían.", "I tuoi dati restano su questo dispositivo e non vengono mai inviati."))
                    .font(Z.body(12))
                    .foregroundColor(Z.dim)
                    .frame(maxWidth: .infinity)
            }
            .padding(20)
        }
        .scrollDismissesKeyboard(.interactively)
    }

    private func cleaned(_ s: String) -> String {
        let t = s.trimmingCharacters(in: .whitespacesAndNewlines)
        return t.isEmpty ? L("你", "You", "Tú", "Tu") : t
    }
}

struct BirthPicker: View {
    @Binding var date: Date

    var body: some View {
        DatePicker("", selection: $date, in: BirthRange.range, displayedComponents: .date)
            .datePickerStyle(.wheel)
            .labelsHidden()
            .environment(\.locale, Lang.current.locale)
            .frame(maxWidth: .infinity)
            .background(RoundedRectangle(cornerRadius: 12).fill(Z.panel2))
    }
}

enum BirthRange {
    private static let startDate = Today.gregorian.date(from: DateComponents(year: 1900, month: 1, day: 1)) ?? Date.distantPast
    static var range: ClosedRange<Date> { startDate...Date() }
}

extension BirthDate {
    init(from date: Date) {
        let c = Today.gregorian.dateComponents([.year, .month, .day], from: date)
        self.init(year: c.year ?? 2000, month: c.month ?? 1, day: c.day ?? 1)
    }

    var date: Date {
        Today.gregorian.date(from: DateComponents(year: year, month: month, day: day)) ?? Date()
    }
}
