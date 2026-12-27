import AppKit
import SwiftUI

// MARK: - Store: the one bridge between the AppKit brain and the SwiftUI window

/// `App` (main.swift) writes to this on the main thread; views only read it
/// and call back through the closures. Keeps SwiftUI out of the pipeline.
final class AppStore: ObservableObject {
    enum HotkeyCapture { case record, cleanup, pasteLast }

    @Published var state: RecordState = .idle
    @Published var page: Page = .home
    @Published var micName = "System default"
    @Published var micSymbol = "laptopcomputer"
    @Published var recordHotkey = "alt+space"
    @Published var cleanupHotkey = "cmd+alt+shift+space"
    @Published var pasteLastHotkey = "ropt+p"
    @Published var audioDevice = ""
    @Published var mics: [String] = []
    @Published var language = "en"
    @Published var minSeconds = 0.35
    @Published var cleanupPrompt = ""
    @Published var sounds = true
    @Published var startSound = "Tink"
    @Published var stopSound = "Pop"
    @Published var musicDuringTake = "pause"
    @Published var launchAtLogin = false
    @Published var engineName = "parakeet"
    @Published var modelMissing = false
    @Published var hotkeyCapture: HotkeyCapture? = nil
    @Published var history: [Transcript] = []
    @Published var stats: [Stats.Take] = []

    var toggleRecording: () -> Void = {}
    var save: ([String: Any]) -> Void = { _ in }
    var refresh: () -> Void = {}
    var captureHotkey: (HotkeyCapture) -> Void = { _ in }
    var openItem: (String) -> Void = { _ in }
    var setLaunchAtLogin: (Bool) -> Void = { _ in }
    var downloadModel: () -> Void = {}
    var playSound: (String) -> Void = { _ in }
}

enum Page: String, CaseIterable, Identifiable, Hashable {
    case home, configuration, sound, history
    var id: String { rawValue }

    var title: String {
        switch self {
        case .home: "Home"
        case .configuration: "Configuration"
        case .sound: "Sound"
        case .history: "History"
        }
    }
    var symbol: String {
        switch self {
        case .home: "house.fill"
        case .configuration: "gearshape.fill"
        case .sound: "speaker.wave.2.fill"
        case .history: "clock.arrow.circlepath"
        }
    }
    /// Icon tile color, matching the screenshot: orange house, gray gears and
    /// speaker, purple history.
    var tint: Color {
        switch self {
        case .home: Color(red: 0.98, green: 0.45, blue: 0.20)
        case .configuration, .sound: Color(white: 0.42)
        case .history: Color(red: 0.55, green: 0.40, blue: 0.95)
        }
    }
}

// MARK: - Window

/// AppKit puts the traffic lights in the window corner after every layout.
/// This window puts them back inside the sidebar plate, off the fillet.
final class SettingsChromeWindow: NSWindow {
    private var placing = false

    override func layoutIfNeeded() {
        super.layoutIfNeeded()
        guard !placing else { return }
        placing = true
        insetTrafficLights()
        tightenCorners()
        placing = false
    }

    func insetTrafficLights() {
        guard let close = standardWindowButton(.closeButton),
              let mini = standardWindowButton(.miniaturizeButton),
              let box = close.superview else { return }
        standardWindowButton(.zoomButton)?.isHidden = true
        let left: CGFloat = 28
        let top: CGFloat = 20
        let gap: CGFloat = 8
        let y = box.bounds.height - top - close.frame.height
        let closeAt = NSPoint(x: left, y: y)
        let miniAt = NSPoint(x: left + close.frame.width + gap, y: y)
        if abs(close.frame.origin.x - closeAt.x) > 0.5 || abs(close.frame.origin.y - closeAt.y) > 0.5 {
            close.setFrameOrigin(closeAt)
        }
        if abs(mini.frame.origin.x - miniAt.x) > 0.5 || abs(mini.frame.origin.y - miniAt.y) > 0.5 {
            mini.setFrameOrigin(miniAt)
        }
    }
}

extension NSWindow {
    /// Unified toolbars round the frame so far the corner eats the side.
    /// Private per-window radius. 12 is closer to a plain border.
    func tightenCorners() {
        let sel = NSSelectorFromString("_setCornerRadius:")
        guard let method = class_getInstanceMethod(NSWindow.self, sel) else { return }
        typealias SetRadius = @convention(c) (AnyObject, Selector, CGFloat) -> Void
        let set = unsafeBitCast(method_getImplementation(method), to: SetRadius.self)
        set(self, sel, 12)
    }
}

final class SettingsWindowController: NSWindowController, NSWindowDelegate {
    private let store: AppStore
    /// Whoever was in front when the window opened. Opening the window makes
    /// Whisper the active app, and paste() posts ⌘V to the active app, so on
    /// close we hand focus straight back or every later take would paste
    /// into our own window.
    private var previousApp: NSRunningApplication?

    init(store: AppStore) {
        self.store = store
        let host = NSHostingController(rootView: SettingsRoot().environmentObject(store))
        // The host stays the content view. A glass container around it lifts
        // the plates over the type and the lens smears every label.
        let w = SettingsChromeWindow(contentViewController: host)
        w.styleMask = [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView]
        w.title = ""
        w.titleVisibility = .hidden
        w.titlebarAppearsTransparent = true
        w.toolbarStyle = .unifiedCompact
        w.isOpaque = false
        w.backgroundColor = .clear
        w.hasShadow = false
        w.titlebarSeparatorStyle = .none
        w.isMovableByWindowBackground = true
        w.appearance = NSAppearance(named: .darkAqua)
        w.isReleasedWhenClosed = false
        w.standardWindowButton(.zoomButton)?.isHidden = true
        w.standardWindowButton(.closeButton)?.isHidden = true
        w.standardWindowButton(.miniaturizeButton)?.isHidden = true
        w.tightenCorners()
        w.setContentSize(NSSize(width: 900, height: 620))
        w.minSize = NSSize(width: 720, height: 480)
        w.center()
        w.setFrameAutosaveName("SettingsWindow")
        super.init(window: w)
        w.delegate = self
        // No full-window plate. A plate is an edge, and the point is that the
        // desktop shows through between the floating pieces.
        host.view.wantsLayer = true
        host.view.layer?.backgroundColor = NSColor.clear.cgColor
    }

    func windowWillClose(_ notification: Notification) {
        store.hotkeyCapture = nil
        if let prev = previousApp, prev.processIdentifier != ProcessInfo.processInfo.processIdentifier {
            prev.activate()
        }
        previousApp = nil
    }

    func windowDidBecomeKey(_ notification: Notification) {
        store.refresh()
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) is not supported") }

    /// App that was in front when this window opened, if it is still not us.
    func rememberedApp() -> NSRunningApplication? {
        guard let prev = previousApp,
              prev.processIdentifier != ProcessInfo.processInfo.processIdentifier else { return nil }
        return prev
    }

    /// Used as the stats `app` when Whisper itself is frontmost at paste time.
    func recordedAppName() -> String {
        guard let prev = rememberedApp() else { return "" }
        return prev.localizedName ?? prev.bundleIdentifier ?? ""
    }

    /// Bring the window up on a page. Accessory apps are not "active", so
    /// activate first or the window comes up behind whatever is focused.
    func show(page: Page) {
        store.page = page
        if !NSApp.isActive { previousApp = NSWorkspace.shared.frontmostApplication }
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
        (window as? SettingsChromeWindow)?.insetTrafficLights()
    }
}

// MARK: - Root: sidebar + page

struct SettingsRoot: View {
    @EnvironmentObject var store: AppStore

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            rail
            page(store.page)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
        .padding(16)
        .ignoresSafeArea()
        .font(WhisperType.text(14))
        .toolbarBackground(.hidden, for: .windowToolbar)
        .scrollContentBackground(.hidden)
        .background(Color.clear)
        .frame(minWidth: 720, minHeight: 420)
    }

    private var rail: some View {
        VStack(alignment: .center, spacing: 8) {
            WindowControls()
            IconRail()
        }
    }

    @ViewBuilder
    private func page(_ p: Page) -> some View {
        switch p {
        case .home: HomeView()
        case .configuration: ConfigurationView()
        case .sound: SoundView()
        case .history: HistoryView()
        }
    }

}

/// Close and minimize, centered on the icon column. The system traffic lights
/// stay hidden. The plate hugs the two lights. Marks show only while the pill
/// is hovered, the way macOS 27 does.
struct WindowControls: View {
    @State private var hover = false
    @State private var isKey = true

    var body: some View {
        HStack(spacing: 7) {
            TrafficLight(symbol: "xmark", active: isKey, showsMark: hover && isKey,
                         top: Color(red: 1, green: 0.58, blue: 0.50),
                         mid: Color(red: 1, green: 0.34, blue: 0.30),
                         low: Color(red: 0.82, green: 0.16, blue: 0.14)) {
                NSApp.keyWindow?.performClose(nil)
            }
            TrafficLight(symbol: "minus", active: isKey, showsMark: hover && isKey,
                         top: Color(red: 1, green: 0.90, blue: 0.45),
                         mid: Color(red: 0.99, green: 0.72, blue: 0.10),
                         low: Color(red: 0.84, green: 0.52, blue: 0.02)) {
                NSApp.keyWindow?.miniaturize(nil)
            }
        }
        .padding(.horizontal, 7)
        .padding(.vertical, 4)
        .fixedSize()
        .background(ClearGlass(radius: 11, regular: true))
        .background(KeyWindowFlag(isKey: $isKey))
        .onHover { hover = $0 }
    }
}

/// Active lights have a top shine and a bounce of light off the bottom.
/// Unfocused windows go flat gray, same as the system buttons.
private struct TrafficLight: View {
    let symbol: String
    var active: Bool
    var showsMark: Bool
    let top: Color
    let mid: Color
    let low: Color
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            ZStack {
                if active {
                    Circle().fill(
                        LinearGradient(stops: [
                            .init(color: top, location: 0),
                            .init(color: mid, location: 0.42),
                            .init(color: low, location: 0.72),
                            .init(color: mid, location: 1),
                        ], startPoint: .top, endPoint: .bottom)
                    )
                    Circle().fill(
                        RadialGradient(
                            colors: [Color.white.opacity(0.72), Color.white.opacity(0)],
                            center: UnitPoint(x: 0.5, y: 1.05),
                            startRadius: 0,
                            endRadius: 8
                        )
                    )
                    Ellipse()
                        .fill(Color.white.opacity(0.62))
                        .frame(width: 8, height: 3.2)
                        .blur(radius: 0.5)
                        .offset(y: -4.2)
                    Circle().stroke(Color.black.opacity(0.22), lineWidth: 0.4)
                } else {
                    Circle().fill(Color(white: 0.46))
                }
                if showsMark {
                    mark
                }
            }
            .frame(width: 14, height: 14)
        }
        .buttonStyle(.plain)
    }

    @ViewBuilder
    private var mark: some View {
        if symbol == "minus" {
            Capsule()
                .fill(Color.black)
                .frame(width: 7, height: 1.6)
        } else {
            Image(systemName: "xmark")
                .font(.system(size: 7, weight: .black))
                .foregroundStyle(.black)
        }
    }
}

/// Reports whether this window is key. The plate's glass view does not take hits.
private struct KeyWindowFlag: NSViewRepresentable {
    @Binding var isKey: Bool

    func makeNSView(context: Context) -> KeyFlagView {
        let view = KeyFlagView()
        view.onChange = { isKey = $0 }
        return view
    }

    func updateNSView(_ view: KeyFlagView, context: Context) {
        view.onChange = { isKey = $0 }
    }
}

private final class KeyFlagView: NSView {
    var onChange: ((Bool) -> Void)?
    private var tokens: [NSObjectProtocol] = []

    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        tokens.forEach(NotificationCenter.default.removeObserver)
        tokens.removeAll()
        guard let window else {
            onChange?(false)
            return
        }
        onChange?(window.isKeyWindow)
        for name in [NSWindow.didBecomeKeyNotification, NSWindow.didResignKeyNotification] {
            tokens.append(NotificationCenter.default.addObserver(forName: name, object: window, queue: .main) { [weak self] note in
                self?.onChange?((note.object as? NSWindow)?.isKeyWindow ?? false)
            })
        }
    }

    deinit {
        tokens.forEach(NotificationCenter.default.removeObserver)
    }
}

/// Libron for the words you read. Small captions stay the system face.
enum WhisperType {
    static func text(_ size: CGFloat, bold: Bool = false) -> Font {
        .custom(bold ? "Libron-Bold" : "Libron-Regular", size: size)
    }
}

/// The card's plate, as a SwiftUI background. Content stays a sibling, so the
/// glass does not bend the text. A little frost and grain, still clear.
struct ClearGlass: NSViewRepresentable {
    var radius: CGFloat
    var tint: NSColor = WhisperGlass.settingsTint
    var grain: CGFloat = 0.22
    var frost: CGFloat = 0.09
    var wash: NSColor? = nil
    var rimAlpha: CGFloat = 1
    var regular: Bool = false

    func makeNSView(context: Context) -> LiquidGlassPlate {
        let plate = LiquidGlassPlate(frame: .zero)
        plate.setCornerRadius(radius)
        plate.setFinish(grain: grain, frost: frost, tint: tint, wash: wash, rimAlpha: rimAlpha, regular: regular)
        return plate
    }

    func updateNSView(_ plate: LiquidGlassPlate, context: Context) {
        plate.setCornerRadius(radius)
        plate.setFinish(grain: grain, frost: frost, tint: tint, wash: wash, rimAlpha: rimAlpha, regular: regular)
    }
}

/// One glass square per page. White icon, no color tile, no label.
struct IconRail: View {
    @EnvironmentObject var store: AppStore

    var body: some View {
        VStack(spacing: 8) {
            ForEach(Page.allCases) { page in
                let on = store.page == page
                Button { store.page = page } label: {
                    ZStack {
                        Color.clear
                        Image(systemName: page.symbol)
                            .font(.system(size: 15, weight: .semibold))
                            .foregroundStyle(.white.opacity(on ? 1 : 0.55))
                    }
                    .frame(width: 36, height: 36)
                    .contentShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                    .background(ClearGlass(radius: 8))
                }
                .buttonStyle(.plain)
                .help(page.title)
            }
        }
    }
}

/// Finds the enclosing scroll view and swaps in the glass knob.
private struct GlassScrollerInstaller: NSViewRepresentable {
    func makeNSView(context: Context) -> GlassScrollerInstallerView { GlassScrollerInstallerView() }
    func updateNSView(_ view: GlassScrollerInstallerView, context: Context) { view.install() }
}

private final class GlassScrollerInstallerView: NSView {
    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        install()
    }

    func install() {
        guard let scroll = enclosingScrollView else { return }
        if scroll.scrollerStyle != .overlay { scroll.scrollerStyle = .overlay }
        if scroll.autohidesScrollers { scroll.autohidesScrollers = false }
        scroll.hasHorizontalScroller = false
        if !(scroll.verticalScroller is GlassScroller) {
            scroll.verticalScroller = GlassScroller(frame: scroll.verticalScroller?.frame ?? .zero)
        }
    }
}

/// Dark capsule. Drawn in `drawKnob` so a live glass view is not moved on every scroll tick.
private final class GlassScroller: NSScroller {
    override class var isCompatibleWithOverlayScrollers: Bool { true }

    override class func scrollerWidth(for controlSize: NSControl.ControlSize, scrollerStyle: NSScroller.Style) -> CGFloat {
        scrollerStyle == .overlay ? 18 : super.scrollerWidth(for: controlSize, scrollerStyle: scrollerStyle)
    }

    override func drawKnobSlot(in slotRect: NSRect, highlight: Bool) {}

    override func drawKnob() {
        let slot = rect(for: .knobSlot)
        let knob = rect(for: .knob)
        guard knob.height > 1, slot.height > 1, knob.height < slot.height - 2 else { return }
        let width = min(14, max(slot.width - 3, 10))
        var height = max(knob.height + 18, 48)
        height = min(height, slot.height - 4)
        var y = knob.midY - height / 2
        y = min(max(y, slot.minY + 2), slot.maxY - height - 2)
        let rect = NSRect(x: slot.midX - width / 2, y: y, width: width, height: height)
        let path = NSBezierPath(roundedRect: rect, xRadius: width / 2, yRadius: width / 2)
        NSColor(calibratedWhite: 0.02, alpha: 0.78).setFill()
        path.fill()
        NSColor(calibratedWhite: 1, alpha: 0.16).setStroke()
        path.lineWidth = 1
        path.stroke()
    }
}

extension View {
    /// Put this on scroll content so the installer sits inside the scroll view.
    func glassScrollKnob() -> some View {
        background(GlassScrollerInstaller())
    }

}

/// Scroll view whose top edge stays solid until the content has actually moved up.
/// The fade only appears once you push past the top, and only while more content is below.
struct SoftScrollView<Content: View>: View {
    var lockWhenFits: Bool = false
    /// History keeps a dissolve on the bottom edge even when the offset math misses a lazy list.
    var pinBottomFade: Bool = false
    @ViewBuilder var content: () -> Content
    @State private var offset: CGFloat = 0
    @State private var contentHeight: CGFloat = 0
    @State private var viewport: CGFloat = 0

    private var overflows: Bool { viewport > 1 && contentHeight > viewport + 4 }
    private var showTopFade: Bool { overflows && offset < -8 }
    private var showBottomFade: Bool {
        pinBottomFade || (overflows && contentHeight - viewport + offset > 24)
    }

    var body: some View {
        ScrollView {
            content()
                .background {
                    GeometryReader { geo in
                        Color.clear.preference(
                            key: SoftScrollKey.self,
                            value: SoftScrollInfo(
                                offset: geo.frame(in: .named("softScroll")).minY,
                                height: geo.size.height
                            )
                        )
                    }
                }
        }
        .coordinateSpace(name: "softScroll")
        .background {
            GeometryReader { geo in
                Color.clear.preference(key: SoftViewportKey.self, value: geo.size.height)
            }
        }
        .onPreferenceChange(SoftScrollKey.self) { info in
            let next = info.offset.rounded()
            if next != offset { offset = next }
            let height = info.height.rounded()
            if height != contentHeight { contentHeight = height }
        }
        .onPreferenceChange(SoftViewportKey.self) { height in
            let next = height.rounded()
            if next != viewport { viewport = next }
        }
        .scrollDisabled(lockWhenFits && !overflows)
        .scrollContentBackground(.hidden)
        .scrollIndicators(lockWhenFits && !overflows ? .hidden : .visible)
        .mask { fadeMask }
    }

    @ViewBuilder
    private var fadeMask: some View {
        if showTopFade || showBottomFade {
            VStack(spacing: 0) {
                if showTopFade {
                    LinearGradient(stops: [
                        .init(color: .black.opacity(0.2), location: 0),
                        .init(color: .black.opacity(0.72), location: 0.55),
                        .init(color: .black, location: 1),
                    ], startPoint: .top, endPoint: .bottom)
                        .frame(height: 64)
                }
                Rectangle().fill(Color.black)
                if showBottomFade {
                    LinearGradient(colors: [.black, .clear], startPoint: .top, endPoint: .bottom)
                        .frame(height: 56)
                }
            }
        } else {
            Rectangle().fill(Color.black)
        }
    }
}

private struct SoftScrollInfo: Equatable {
    var offset: CGFloat
    var height: CGFloat
}

private struct SoftScrollKey: PreferenceKey {
    static var defaultValue = SoftScrollInfo(offset: 0, height: 0)
    static func reduce(value: inout SoftScrollInfo, nextValue: () -> SoftScrollInfo) {
        let next = nextValue()
        if next.height > 0 { value = next }
    }
}

private struct SoftViewportKey: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) {
        value = nextValue()
    }
}

// MARK: - Shared chrome (pages live in UI/*View.swift)

/// Shared page frame: title row where the screenshot has "All time ⌃" /
/// search, then the content column with the same 28pt gutters.
struct PageScaffold<Content: View>: View {
    var lockWhenFits: Bool = false
    @ViewBuilder let content: () -> Content

    var body: some View {
        SoftScrollView(lockWhenFits: lockWhenFits) {
            VStack(alignment: .leading, spacing: 10) {
                content()
            }
            .padding(.bottom, 16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .glassScrollKnob()
        }
        .background(Color.clear)
    }
}

struct Placeholder: View {
    let text: String
    var body: some View {
        Text(text)
            .foregroundStyle(.tertiary)
            .frame(maxWidth: .infinity, minHeight: 120)
            .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(Color.white.opacity(0.06)))
    }
}

/// Titled rounded card used by Configuration and Sound.
struct SettingsGroup<Content: View>: View {
    let title: String
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(.secondary)
                .padding(.horizontal, 14)
                .padding(.top, 12)
            VStack(spacing: 0) { content() }
        }
        .padding(.bottom, 6)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(ClearGlass(radius: 18))
    }
}

struct SettingsRow<Trailing: View>: View {
    let title: String
    var subtitle: String? = nil
    @ViewBuilder var trailing: () -> Trailing

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(WhisperType.text(15))
                if let subtitle {
                    Text(subtitle)
                        .font(.system(size: 12))
                        .foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 12)
            trailing()
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
    }
}

struct SettingsDivider: View {
    var body: some View {
        Divider().padding(.leading, 14)
    }
}
