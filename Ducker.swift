import AppKit
import CoreAudio
import AudioToolbox
import Foundation

/// Keeps whatever is playing out of the take. `musicDuringTake` in config.json:
/// "pause" (the default) pauses the current player and mutes the speakers if
/// needed, "mute" mutes the speakers, "lower" drops the volume to 30%, "off"
/// leaves playback alone. Pause uses Core Audio to see who is actually
/// outputting sound, then the play/pause media key, which reaches browsers
/// that ignore Now Playing commands. Speakers still mute so a missed pause
/// cannot leak into the take. Wired headphones skip the volume change. Only
/// what we changed is put back.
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

        if mode == "pause" || mode == "mute" {
            pausePlayingMedia()
        }
        // Mute right away on pause too: browser media keys are unreliable, and
        // even a short leak of music lands in the take.
        duckVolume(mode == "pause" ? "mute" : mode)
    }

    static func restore() {
        restoreVolume()
        resumePausedMedia()
    }

    // MARK: Pause whatever is playing

    /// True when some process other than Whisper is sending audio to an output.
    static func othersArePlaying() -> Bool {
        let me = pid_t(ProcessInfo.processInfo.processIdentifier)
        var listAddr = addr(kAudioHardwarePropertyProcessObjectList)
        var size: UInt32 = 0
        let sys = AudioObjectID(kAudioObjectSystemObject)
        guard AudioObjectGetPropertyDataSize(sys, &listAddr, 0, nil, &size) == noErr, size > 0 else {
            return deviceIsRunningSomewhere()
        }
        let count = Int(size) / MemoryLayout<AudioObjectID>.size
        var ids = [AudioObjectID](repeating: 0, count: count)
        let st = ids.withUnsafeMutableBytes { buf -> OSStatus in
            guard let base = buf.baseAddress else { return -1 }
            return AudioObjectGetPropertyData(sys, &listAddr, 0, nil, &size, base)
        }
        guard st == noErr else { return deviceIsRunningSomewhere() }
        for id in ids {
            let pid = get(id, addr(kAudioProcessPropertyPID), pid_t(0)) ?? -1
            if pid == me { continue }
            if get(id, addr(kAudioProcessPropertyIsRunningOutput), UInt32(0)) == 1 { return true }
        }
        return false
    }

    private static func pausePlayingMedia() {
        guard !pausedMedia, othersArePlaying() else { return }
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
        // Don't toggle if the user already started playback again mid-take.
        guard !othersArePlaying() else { return }
        postPlayPause()
        NSLog("Whisper: resumed playback after the take")
    }

    /// Same HID play/pause tap the keyboard sends. MediaRemote commands miss
    /// Chromium and other browsers; this key does not.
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
            ev.cgEvent?.post(tap: .cgSessionEventTap)
        }
        post(true)
        post(false)
    }

    private static func deviceIsRunningSomewhere() -> Bool {
        guard let dev = defaultOutput() else { return false }
        return get(dev, addr(kAudioDevicePropertyDeviceIsRunningSomewhere), UInt32(0)) == 1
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
