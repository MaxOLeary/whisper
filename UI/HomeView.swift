import AppKit
import SwiftUI

// MARK: - Home: a 2 by 2 of stat bubbles, record bar underneath at the same width

struct HomeView: View {
    @EnvironmentObject var store: AppStore
    @State private var range: Stats.Range = .all

    private var snap: Stats.Snapshot {
        Stats.snapshot(stats: store.stats, history: store.history, range: range)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            tiles
            HomeStartBar()
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Color.clear)
        .onAppear { store.refresh() }
    }

    /// Speed is the top-left bubble. The other three read across, then down.
    private var tiles: some View {
        let s = snap
        return VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                StatTile(value: "\(s.averageSpeed)", unit: "wpm") { rangeMenu }
                StatTile(value: s.words.formatted(), unit: nil) { Text("Words") }
            }
            HStack(spacing: 12) {
                StatTile(value: "\(s.appsUsed)", unit: nil) { Text("Apps used") }
                StatTile(value: Stats.formatTimeSaved(minutes: s.timeSavedMinutes), unit: nil) { Text("Time saved") }
            }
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
                Text("Speed")
                Image(systemName: "chevron.up.chevron.down")
                    .font(.system(size: 9, weight: .semibold))
            }
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
    }

}

/// Same width as the two stat columns, sitting under them.
struct HomeStartBar: View {
    @EnvironmentObject var store: AppStore

    private var isTranscribing: Bool {
        if case .transcribing = store.state { return true }
        return false
    }

    var body: some View {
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
                .font(.system(size: 15, weight: .medium))
                .foregroundStyle(.secondary)
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(value)
                    .font(WhisperType.text(34, bold: true))
                if let unit {
                    Text(unit)
                        .font(.system(size: 15, weight: .medium))
                        .foregroundStyle(.secondary)
                }
            }
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 16)
        .frame(maxWidth: .infinity, minHeight: 112, alignment: .leading)
        .background(ClearGlass(radius: 20))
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
                .font(WhisperType.text(17))
                .foregroundStyle(.primary)
            Spacer(minLength: 12)
            trailing()
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 14)
        .background(hover ? Color.primary.opacity(0.05) : Color.clear)
        .contentShape(Rectangle())
        .onHover { hover = $0 }
    }
}
