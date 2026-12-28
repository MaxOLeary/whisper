import AppKit
import CoreAudio
import AudioToolbox
import Foundation

/// Keeps whatever is playing out of the take. `musicDuringTake` in config.json:
/// "pause" (the default) pauses the current player and mutes the speakers if
/// needed, "mute" mutes the speakers, "lower" drops the volume to 30%, "off"
/// leaves playback alone. A browser can keep an output stream open while the
/// song is paused, so play/pause is sent only when another app is actually
/// producing sound. Speakers still mute so a missed pause cannot leak into
/// the take. Wired headphones skip the volume change. Only what we changed
/// is put back.
enum Ducker {
    static let lowerFactor: Float32 = 0.3

    /// What the output looked like before we touched it. Kept in UserDefaults
    /// too, so a crash mid-take gets fixed on the next launch.
    private struct Saved: Codable {
        var uid: String
        var volume: Float32?   // set when we lowered it
        var unmute: Bool       // true when we muted it
    }
    private static let key = "duckerSaved"
    private static let pauseKey = "duckerPausedMedia"
    private static var saved: Saved?
    private static var pausedMedia = false

    static func duck(_ mode: String) {
        guard mode == "lower" || mode == "mute" || mode == "pause" else { return }

        // Mute right away on pause too: browser media keys are unreliable, and
        // even a short leak of music lands in the take. The process tap still
        // hears the other app while the speakers are muted.
        duckVolume(mode == "pause" ? "mute" : mode)
        if mode == "pause" || mode == "mute" {
            pausePlayingMedia()
        }
    }

    static func restore() {
        restoreVolume()
        resumePausedMedia()
    }

    // MARK: Pause whatever is playing

    /// Peak above this is treated as audible playback. A paused browser stream
    /// measures 0; music on this Mac has been well above 0.4.
    private static let audiblePeak: Float = 0.01

    private static func pausePlayingMedia() {
        guard !pausedMedia else { return }
        guard othersAreAudible() else {
            NSLog("Whisper: nothing audible to pause")
            return
        }
        postPlayPause()
        pausedMedia = true
        UserDefaults.standard.set(true, forKey: pauseKey)
        NSLog("Whisper: paused playback for this take")
    }

    private static func resumePausedMedia() {
        let shouldResume = pausedMedia || UserDefaults.standard.bool(forKey: pauseKey)
        pausedMedia = false
        UserDefaults.standard.removeObject(forKey: pauseKey)
        guard shouldResume else { return }
        // Don't toggle if the user already started playback again mid-take,
        // or if the pause key never actually stopped the player.
        guard !othersAreAudible() else { return }
        postPlayPause()
        NSLog("Whisper: resumed playback after the take")
    }

    /// True only when another app is producing sound we can hear. An open but
    /// paused output stream does not count: treating that as playing sends
    /// play/pause and starts the song, and stopping the take can start it again.
    private static func othersAreAudible() -> Bool {
        guard #available(macOS 14.2, *) else { return false }
        guard let peak = otherPlaybackPeak() else {
            NSLog("Whisper: could not hear other apps; leaving playback alone")
            return false
        }
        NSLog("Whisper: other playback peak %.4f", peak)
        return peak > audiblePeak
    }

    /// Mix of every process except Whisper. Nil when the tap cannot be built.
    @available(macOS 14.2, *)
    private static func otherPlaybackPeak() -> Float? {
        var exclude: [AudioObjectID] = []
        if let me = ownProcessObject() { exclude.append(me) }
        let desc = CATapDescription(stereoGlobalTapButExcludeProcesses: exclude)
        desc.name = "Whisper playback check"
        desc.isPrivate = true
        desc.muteBehavior = CATapMuteBehavior.unmuted

        var tapID = AudioObjectID(0)
        guard AudioHardwareCreateProcessTap(desc, &tapID) == noErr, tapID != 0 else { return nil }
        defer { AudioHardwareDestroyProcessTap(tapID) }

        let aggDesc: [String: Any] = [
            kAudioAggregateDeviceNameKey: "WhisperPlaybackTap",
            kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceTapListKey: [[kAudioSubTapUIDKey: desc.uuid.uuidString]],
            kAudioAggregateDeviceTapAutoStartKey: true
        ]
        var aggID = AudioDeviceID(0)
        guard AudioHardwareCreateAggregateDevice(aggDesc as CFDictionary, &aggID) == noErr, aggID != 0 else {
            return nil
        }
        defer { AudioHardwareDestroyAggregateDevice(aggID) }

        final class Peak: @unchecked Sendable {
            var value: Float = 0
            var calls = 0
        }
        let peak = Peak()
        let callback: AudioDeviceIOProc = { _, _, input, _, _, _, client in
            let peak = Unmanaged<Peak>.fromOpaque(client!).takeUnretainedValue()
            peak.calls += 1
            let buffers = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: input))
            for buf in buffers {
                guard let data = buf.mData else { continue }
                let n = Int(buf.mDataByteSize) / MemoryLayout<Float>.size
                let samples = data.assumingMemoryBound(to: Float.self)
                for i in 0..<n { peak.value = max(peak.value, abs(samples[i])) }
            }
            return noErr
        }
        var procID: AudioDeviceIOProcID?
        let ctx = Unmanaged.passUnretained(peak).toOpaque()
        guard AudioDeviceCreateIOProcID(aggID, callback, ctx, &procID) == noErr, let procID else { return nil }
        defer { AudioDeviceDestroyIOProcID(aggID, procID) }
        guard AudioDeviceStart(aggID, procID) == noErr else { return nil }
        usleep(280_000)
        AudioDeviceStop(aggID, procID)
        guard peak.calls > 0 else { return nil }
        return peak.value
    }

    private static func ownProcessObject() -> AudioObjectID? {
        let me = pid_t(ProcessInfo.processInfo.processIdentifier)
        var listAddr = addr(kAudioHardwarePropertyProcessObjectList)
        var size: UInt32 = 0
        let sys = AudioObjectID(kAudioObjectSystemObject)
        guard AudioObjectGetPropertyDataSize(sys, &listAddr, 0, nil, &size) == noErr, size > 0 else { return nil }
        let count = Int(size) / MemoryLayout<AudioObjectID>.size
        var ids = [AudioObjectID](repeating: 0, count: count)
        let st = ids.withUnsafeMutableBytes { buf -> OSStatus in
            guard let base = buf.baseAddress else { return -1 }
            return AudioObjectGetPropertyData(sys, &listAddr, 0, nil, &size, base)
        }
        guard st == noErr else { return nil }
        for id in ids {
            if get(id, addr(kAudioProcessPropertyPID), pid_t(0)) == me { return id }
        }
        return nil
    }

    /// Same HID play/pause tap the keyboard sends. Posted once: a second tap
    /// can toggle the player straight back. MediaRemote commands miss browsers.
    private static func postPlayPause() {
        func post(_ down: Bool) {
            let flags = NSEvent.ModifierFlags(rawValue: UInt(down ? 0xa00 : 0xb00))
            let data1 = Int((16 << 16) | ((down ? 0xa : 0xb) << 8))
            guard let ev = NSEvent.otherEvent(with: .systemDefined,
                                              location: .zero,
                                              modifierFlags: flags,
                                              timestamp: 0,
                                              windowNumber: 0,
                                              context: nil,
                                              subtype: 8,
                                              data1: data1,
                                              data2: -1) else { return }
            ev.cgEvent?.post(tap: .cghidEventTap)
        }
        post(true)
        post(false)
    }

    // MARK: Volume

    private static func duckVolume(_ mode: String) {
        guard saved == nil, mode == "lower" || mode == "mute",
              let dev = defaultOutput(), !isWiredHeadphones(dev), let uid = uid(of: dev) else { return }
        if mute(of: dev) == true { return }   // already silent, nothing to do
        var s = Saved(uid: uid, volume: nil, unmute: false)
        if mode == "mute", setMute(dev, true) {
            s.unmute = true
        } else if let v = volume(of: dev), setVolume(dev, mode == "mute" ? 0 : v * lowerFactor) {
            s.volume = v   // "lower", or "mute" on a device with no mute switch
        } else {
            return         // no volume control (some HDMI / USB outputs)
        }
        saved = s
        if let data = try? JSONEncoder().encode(s) { UserDefaults.standard.set(data, forKey: key) }
    }

    private static func restoreVolume() {
        let s = saved ?? UserDefaults.standard.data(forKey: key).flatMap { try? JSONDecoder().decode(Saved.self, from: $0) }
        saved = nil
        UserDefaults.standard.removeObject(forKey: key)
        guard let s, let dev = device(uid: s.uid) else { return }
        if let v = s.volume { _ = setVolume(dev, v) }
        if s.unmute { _ = setMute(dev, false) }
    }

    // MARK: Core Audio

    private static func addr(_ sel: AudioObjectPropertySelector,
                             _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: sel, mScope: scope, mElement: kAudioObjectPropertyElementMain)
    }

    private static func get<T: BitwiseCopyable>(_ obj: AudioObjectID, _ a: AudioObjectPropertyAddress, _ initial: T) -> T? {
        var a = a, v = initial, size = UInt32(MemoryLayout<T>.size)
        return AudioObjectGetPropertyData(obj, &a, 0, nil, &size, &v) == noErr ? v : nil
    }

    private static func set<T: BitwiseCopyable>(_ obj: AudioObjectID, _ a: AudioObjectPropertyAddress, _ value: T) -> Bool {
        var a = a, v = value
        var settable: DarwinBoolean = false
        guard AudioObjectHasProperty(obj, &a), AudioObjectIsPropertySettable(obj, &a, &settable) == noErr,
              settable.boolValue else { return false }
        return AudioObjectSetPropertyData(obj, &a, 0, nil, UInt32(MemoryLayout<T>.size), &v) == noErr
    }

    private static func defaultOutput() -> AudioDeviceID? {
        get(AudioObjectID(kAudioObjectSystemObject), addr(kAudioHardwarePropertyDefaultOutputDevice), AudioDeviceID(0))
            .flatMap { $0 == 0 ? nil : $0 }
    }

    /// The headphone jack: built-in transport, "hdpn" data source. Bluetooth
    /// and USB count as speakers on purpose; they could be either.
    private static func isWiredHeadphones(_ dev: AudioDeviceID) -> Bool {
        let hdpn: UInt32 = 0x6864_706E   // 'hdpn'
        return get(dev, addr(kAudioDevicePropertyTransportType), UInt32(0)) == kAudioDeviceTransportTypeBuiltIn
            && get(dev, addr(kAudioDevicePropertyDataSource, kAudioObjectPropertyScopeOutput), UInt32(0)) == hdpn
    }

    private static func uid(of dev: AudioDeviceID) -> String? {
        var a = addr(kAudioDevicePropertyDeviceUID)
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        var out: Unmanaged<CFString>?
        guard AudioObjectGetPropertyData(dev, &a, 0, nil, &size, &out) == noErr, let out else { return nil }
        return out.takeRetainedValue() as String
    }

    private static func device(uid: String) -> AudioDeviceID? {
        var a = addr(kAudioHardwarePropertyTranslateUIDToDevice)
        var cf = uid as CFString
        var dev = AudioDeviceID(0)
        var size = UInt32(MemoryLayout<AudioDeviceID>.size)
        let st = withUnsafeMutablePointer(to: &cf) { p in
            AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &a,
                                       UInt32(MemoryLayout<CFString>.size), p, &size, &dev)
        }
        return st == noErr && dev != 0 ? dev : nil
    }

    private static let volumeAddr = addr(kAudioHardwareServiceDeviceProperty_VirtualMainVolume, kAudioObjectPropertyScopeOutput)
    private static let muteAddr = addr(kAudioDevicePropertyMute, kAudioObjectPropertyScopeOutput)

    private static func volume(of dev: AudioDeviceID) -> Float32? { get(dev, volumeAddr, Float32(0)) }
    private static func setVolume(_ dev: AudioDeviceID, _ v: Float32) -> Bool { set(dev, volumeAddr, v) }
    private static func mute(of dev: AudioDeviceID) -> Bool? { get(dev, muteAddr, UInt32(0)).map { $0 != 0 } }
    private static func setMute(_ dev: AudioDeviceID, _ on: Bool) -> Bool { set(dev, muteAddr, UInt32(on ? 1 : 0)) }
}
