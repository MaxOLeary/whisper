import AppKit
import SwiftUI

// MARK: - Home: range picker, stat tiles, Get started

struct HomeView: View {
    @EnvironmentObject var store: AppStore
    @State private var range: Stats.Range = .all

    private var snap: Stats.Snapshot {
        Stats.snapshot(stats: store.stats, history: store.history, range: range)
    }

    private var isTranscribing: Bool {
        if case .transcribing = store.state { return true }
        return false
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            tiles
            startRecording
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Color.clear)
        .onAppear { store.refresh() }
    }

    private var tiles: some View {
        let s = snap
        return HStack(alignment: .center, spacing: 8) {
            StatTile(value: "\(s.averageSpeed)", unit: "wpm") { rangeMenu }
            StatTile(value: s.words.formatted(), unit: nil) { Text("Words") }
            StatTile(value: "\(s.appsUsed)", unit: nil) { Text("Apps used") }
            StatTile(value: Stats.formatTimeSaved(minutes: s.timeSavedMinutes), unit: nil) { Text("Time saved") }
        }
    }

    /// Range lives inside the speed bubble, not as a title on the glass.
    private var rangeMenu: some View {
        Menu {
            ForEach(Stats.Range.allCases, id: \.self) { r in
                Button(r.title) { range = r }
            }
        } label: {
            HStack(spacing: 4) {
                Text("Average speed")
                Image(systemName: "chevron.up.chevron.down")
                    .font(.system(size: 9, weight: .semibold))
            }
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
    }

    /// The other pages already live in the sidebar. Home only offers the hotkey.
    private var startRecording: some View {
        Button {
            store.toggleRecording()
        } label: {
            GetStartedRow(title: "Start recording", symbol: "mic.fill") {
                KeycapsView(hotkey: store.recordHotkey)
            }
        }
        .buttonStyle(.plain)
        .disabled(isTranscribing)
        .frame(maxWidth: .infinity)
        .background(ClearGlass(radius: 16))
    }
}

struct StatTile<Label: View>: View {
    let value: String
    let unit: String?
    @ViewBuilder var label: () -> Label

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            label()
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(.secondary)
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(value)
                    .font(WhisperType.text(20, bold: true))
                if let unit {
                    Text(unit)
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(.secondary)
                }
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, minHeight: 72, alignment: .leading)
        .background(ClearGlass(radius: 16))
    }
}

struct GetStartedRow<Trailing: View>: View {
    let title: String
    let symbol: String
    @ViewBuilder var trailing: () -> Trailing
    @State private var hover = false

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: symbol)
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(.white)
            Text(title)
                .font(WhisperType.text(15))
                .foregroundStyle(.primary)
            Spacer(minLength: 12)
            trailing()
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .background(hover ? Color.primary.opacity(0.05) : Color.clear)
        .contentShape(Rectangle())
        .onHover { hover = $0 }
    }
}
