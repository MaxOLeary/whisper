import Foundation

/// Spelled-out numbers become digits before a take is pasted or written to a
/// meeting note: "twenty five" -> "25", "four point five" -> "4.5",
/// "twenty first" -> "21st", "twenty twenty six" -> "2026".
///
/// Parakeet writes digits on its own most of the time ("25 apples", "$3.50")
/// but not always, and short takes come back spelled out more often. This is
/// plain word matching, no AI, so it only ever touches number words.
///
/// "one" is the one word that is usually not a number ("one of them", "no
/// one", "this one"), so on its own it only turns into 1 next to a unit
/// ("one percent"), after a label ("step one"), or beside another number
/// ("one or two"). Every other number word converts.
enum Numbers {
    /// Number words become digits, then a spoken email or URL is written as
    /// one. Anything that is not an address is left alone, including
    /// "on the dot" and "period".
    static func written(_ text: String) -> String {
        addresses(digitize(text))
    }

    static func digitize(_ text: String) -> String {
        guard !text.isEmpty else { return text }
        let words = tokenize(text)
        guard !words.isEmpty else { return text }

        var out = ""
        var cursor = text.startIndex
        var i = 0
        while i < words.count {
            guard let run = parseRun(words, from: i) else { i += 1; continue }
            let convert: Bool
            if run.numberWords >= 2 {
                convert = true
            } else if run.kind == .ordinal {
                convert = run.value >= 10
            } else if run.value == 1 && run.kind == .unit {
                convert = oneIsANumber(words, at: i)
            } else {
                convert = run.kind != .scale
            }
            if convert {
                let first = words[i]
                let last = words[run.end - 1]
                out += text[cursor..<first.range.lowerBound]
                out += run.rendered
                cursor = last.range.upperBound
            }
            i = run.end
        }
        out += text[cursor...]
        return out
    }

    // MARK: Vocabulary

    private static let units: [String: Int] = [
        "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
        "seven": 7, "eight": 8, "nine": 9,
    ]
    private static let teens: [String: Int] = [
        "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
        "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    ]
    private static let tens: [String: Int] = [
        "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
        "eighty": 80, "ninety": 90,
    ]
    private static let scales: [String: Int] = [
        "hundred": 100, "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000,
    ]
    /// "second" is deliberately absent: "twenty second delay" is a duration.
    /// So are "hundredth" and up, which are usually fractions.
    private static let ordinals: [String: Int] = [
        "first": 1, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
        "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12,
        "thirteenth": 13, "fourteenth": 14, "fifteenth": 15, "sixteenth": 16,
        "seventeenth": 17, "eighteenth": 18, "nineteenth": 19, "twentieth": 20,
        "thirtieth": 30, "fortieth": 40, "fiftieth": 50, "sixtieth": 60, "seventieth": 70,
        "eightieth": 80, "ninetieth": 90,
    ]

    /// After a lone "one", these make it a count: "one percent", "one hour".
    private static let unitsAfterOne: Set<String> = [
        "percent", "dollar", "dollars", "cent", "cents", "buck", "bucks", "o'clock",
        "am", "pm", "hour", "hours", "hr", "hrs", "minute", "minutes", "min", "mins",
        "second", "seconds", "sec", "secs", "day", "days", "week", "weeks", "month", "months",
        "year", "years", "meter", "meters", "metre", "metres", "mile", "miles", "foot", "feet",
        "inch", "inches", "pound", "pounds", "lb", "lbs", "kilogram", "kilograms", "kg",
        "gram", "grams", "mm", "cm", "km", "millimeter", "millimeters", "centimeter",
        "centimeters", "kilometer", "kilometers", "degree", "degrees", "liter", "liters",
        "litre", "litres", "gallon", "gallons", "ounce", "ounces", "oz", "knot", "knots",
        "psi", "hertz", "hz", "volt", "volts", "amp", "amps", "watt", "watts", "byte", "bytes",
        "kb", "mb", "gb", "tb", "x",
    ]
    /// Before a lone "one", these make it a label: "step one", "number one".
    private static let labelsBeforeOne: Set<String> = [
        "number", "chapter", "page", "version", "step", "phase", "part", "level", "figure",
        "section", "item", "option", "room", "floor", "gate", "iteration", "take", "round",
        "week", "day", "stage", "grade", "table", "line", "row", "column", "tier", "plus",
        "minus", "times", "equals",
    ]
    /// "one or two", "one to ten": a number word on the far side settles it.
    private static let joiners: Set<String> = ["or", "to", "and", "through", "by"]

    private enum Kind { case unit, teen, tens, scale, ordinal }

    private static func kind(of w: String) -> (Kind, Int)? {
        if let v = units[w] { return (.unit, v) }
        if let v = teens[w] { return (.teen, v) }
        if let v = tens[w] { return (.tens, v) }
        if let v = scales[w] { return (.scale, v) }
        if let v = ordinals[w] { return (.ordinal, v) }
        return nil
    }

    private static func isNumberWord(_ w: String) -> Bool {
        kind(of: w) != nil || w.allSatisfy(\.isNumber)
    }

    // MARK: Tokens

    private struct Word {
        let text: String            // lowercased
        let range: Range<String.Index>
        let gapBefore: String       // text between the previous word and this one
    }

    private static let wordPattern = try! NSRegularExpression(pattern: "[\\p{L}\\p{N}]+(?:'[\\p{L}]+)*")

    private static func tokenize(_ text: String) -> [Word] {
        let ns = NSRange(text.startIndex..., in: text)
        var words: [Word] = []
        var prevEnd = text.startIndex
        for m in wordPattern.matches(in: text, range: ns) {
            guard let r = Range(m.range, in: text) else { continue }
            words.append(Word(text: text[r].lowercased(), range: r, gapBefore: String(text[prevEnd..<r.lowerBound])))
            prevEnd = r.upperBound
        }
        return words
    }

    // MARK: Parsing

    private struct Run {
        let end: Int            // index after the last word of the run
        let numberWords: Int    // not counting "and" or "point"
        let kind: Kind          // of the only word when numberWords == 1
        let value: Int
        let rendered: String
    }

    /// One number spoken as a phrase, starting at `start`. Nil when the word
    /// there is not a number word. Words only join across a single space or
    /// hyphen, so "five, six" stays two numbers.
    private static func parseRun(_ words: [Word], from start: Int) -> Run? {
        var i = start
        var total = 0          // finished thousands/millions groups
        var current = 0        // the group being spoken now
        var count = 0
        var lastKind: Kind? = nil
        var sawScale = false
        var firstKind: Kind = .unit
        var ordinal: Int? = nil
        var decimals: String? = nil

        func joined(_ k: Int) -> Bool {
            k == start || words[k].gapBefore == " " || words[k].gapBefore == "-"
        }
        /// Can a small number word (one..ninety) add onto `current`?
        func groupOpen(for k: Kind) -> Bool {
            guard let lk = lastKind else { return true }
            if lk == .scale { return true }
            return lk == .tens && current % 10 == 0 && k == .unit   // "twenty" + "five"
        }

        // "a hundred", "a thousand"
        if (words[i].text == "a" || words[i].text == "an"),
           i + 1 < words.count, joined(i + 1), scales[words[i + 1].text] != nil {
            current = 1
            count = 1
            i += 1
        } else if kind(of: words[i].text) == nil {
            return nil
        }

        loop: while i < words.count, joined(i) {
            let w = words[i].text

            if w == "and" {
                guard lastKind == .scale, i + 1 < words.count, joined(i + 1),
                      let (nk, _) = kind(of: words[i + 1].text), nk != .scale else { break }
                i += 1
                continue
            }
            if w == "point" {
                // Digits after the point are read one at a time: "three point one four".
                guard count > 0, ordinal == nil else { break }
                var j = i + 1
                var digits = ""
                while j < words.count, joined(j), let (k, v) = kind(of: words[j].text), k == .unit {
                    digits.append(String(v))
                    j += 1
                }
                guard !digits.isEmpty else { break }
                decimals = digits
                count += digits.count
                i = j
                break
            }
            guard let (k, v) = kind(of: w) else { break }
            if count == 0 { firstKind = k }

            switch k {
            case .unit, .teen, .tens:
                if groupOpen(for: k) {
                    current += v
                } else if k != .unit, !sawScale, total == 0, (1...99).contains(current) {
                    // Two groups read back to back: "twenty twenty six" -> 2026,
                    // "nineteen ninety five" -> 1995, "one twenty" -> 120.
                    total = current * 100
                    current = v
                } else {
                    break loop          // "five six": two separate numbers
                }
            case .scale:
                if v == 100 {
                    guard lastKind != .scale, current > 0 else { break loop }   // "hundred" needs "a" or a count
                    current *= 100
                } else {
                    if lastKind == nil && current == 0 { break loop }           // "thousand" on its own
                    if lastKind == .scale, let lv = scales[words[i - 1].text], lv != 100 { break loop }
                    total += max(current, 1) * v
                    current = 0
                }
                sawScale = true
            case .ordinal:
                // Ends the run: "twenty first" -> 21st.
                guard groupOpen(for: v < 10 ? .unit : .teen) else { break loop }
                current += v
                ordinal = total + current
                count += 1
                lastKind = k
                i += 1
                break loop
            }
            count += 1
            lastKind = k
            i += 1
        }

        guard count > 0 else { return nil }
        let value = total + current
        var rendered = String(value)
        if let decimals { rendered += "." + decimals }
        if let ordinal { rendered = String(ordinal) + ordinalSuffix(ordinal) }
        return Run(end: i, numberWords: count, kind: count == 1 ? firstKind : .unit,
                   value: value, rendered: rendered)
    }

    private static func ordinalSuffix(_ n: Int) -> String {
        let m = n % 100
        if (11...13).contains(m) { return "th" }
        switch n % 10 {
        case 1: return "st"
        case 2: return "nd"
        case 3: return "rd"
        default: return "th"
        }
    }

    /// A lone "one" at `i`: is it a count?
    private static func oneIsANumber(_ words: [Word], at i: Int) -> Bool {
        let prev = i > 0 ? words[i - 1].text : nil
        let next = i + 1 < words.count ? words[i + 1].text : nil
        if let next, unitsAfterOne.contains(next) { return true }
        if let prev, labelsBeforeOne.contains(prev) || prev.allSatisfy(\.isNumber) { return true }
        if let next, joiners.contains(next), i + 2 < words.count, isNumberWord(words[i + 2].text) { return true }
        if let prev, joiners.contains(prev), i >= 2, isNumberWord(words[i - 2].text) { return true }
        return false
    }

    // MARK: Addresses

    /// "test at gmail dot com" -> test@gmail.com. "https colon slash slash
    /// olearyaero dot com" -> https://olearyaero.com. A bare "nytimes dot com"
    /// becomes nytimes.com. "on the dot" has no top-level domain, so it stays.
    private static func addresses(_ text: String) -> String {
        let words = tokenize(text)
        guard !words.isEmpty else { return text }
        var out = ""
        var cursor = text.startIndex
        var i = 0
        while i < words.count {
            guard let span = addressSpan(words, from: i) else { i += 1; continue }
            let first = words[i]
            let last = words[span.end - 1]
            out += text[cursor..<first.range.lowerBound]
            out += span.rendered
            cursor = last.range.upperBound
            i = span.end
        }
        out += text[cursor...]
        return out
    }

    private struct Span {
        let end: Int
        let rendered: String
    }

    /// Spoken symbol inside an address. "dot" in a domain is handled apart
    /// from this, because a domain is labels joined by dots.
    private static let symbols: [String: String] = [
        "dot": ".", "underscore": "_", "dash": "-", "hyphen": "-", "plus": "+"
    ]
    /// After "at", these are real address endings, including short ones
    /// ("pm dot me"). A bare domain does not use this set.
    private static let emailTlds: Set<String> = [
        "com", "org", "net", "edu", "gov", "mil", "io", "ai", "app", "dev", "me",
        "co", "uk", "us", "ca", "de", "fr", "au", "nz", "info", "biz", "xyz",
        "email", "cloud", "design", "studio", "aero", "tech", "tv", "fm"
    ]
    /// Bare "word dot word" only when the ending is obviously a site.
    /// "in", "me", "it", "be" are also English, so they are not in here.
    private static let bareTlds: Set<String> = [
        "com", "org", "net", "edu", "gov", "io", "ai", "app", "dev", "co", "uk",
        "info", "email", "cloud", "aero", "tech", "xyz", "design", "studio"
    ]
    /// First word of a bare domain, or a path piece. Stops "the dot com"
    /// and "slash the".
    private static let addressStop: Set<String> = [
        "the", "a", "an", "on", "at", "to", "for", "and", "or", "of", "in",
        "i", "you", "we", "it", "my", "me", "is", "was", "be", "am", "as", "if",
        "so", "up", "by", "no", "do", "send", "this", "that", "email", "please",
        "hey", "hi", "from", "it's", "its"
    ]

    private static func addressSpan(_ words: [Word], from i: Int) -> Span? {
        if let span = parseScheme(words, from: i) { return span }
        if let span = parseWww(words, from: i) { return span }
        if let span = parseEmail(words, from: i) { return span }
        return parseBare(words, from: i)
    }

    /// Words in one spoken address sit on single spaces.
    private static func adjacent(_ words: [Word], _ i: Int) -> Bool {
        i > 0 && words[i].gapBefore == " "
    }

    private static func isLabel(_ w: String) -> Bool {
        let core = w.replacingOccurrences(of: "'", with: "")
        return !core.isEmpty && core.allSatisfy { $0.isLetter || $0.isNumber } && symbols[w] == nil
    }

    /// Drop the apostrophe in O'Leary so the address is oleary, not o'leary.
    private static func clean(_ w: String) -> String {
        w.replacingOccurrences(of: "'", with: "")
    }

    /// A name word before "at". Not "to", "the", or "email".
    private static func isNamePiece(_ words: [Word], _ i: Int) -> Bool {
        let w = words[i].text
        return isLabel(w) && !addressStop.contains(w)
    }

    /// The next name word belongs to the same local part. A missing space
    /// still joins a number, so O'Leary22 stays one piece.
    private static func nameContinues(_ words: [Word], _ i: Int) -> Bool {
        guard i > 0 else { return false }
        let gap = words[i].gapBefore
        if gap == " " { return true }
        if gap == "" {
            let prevNum = words[i - 1].text.last?.isNumber == true
            let curNum = words[i].text.first?.isNumber == true
            return prevNum != curNum
        }
        return false
    }

    /// The next domain label, whether the dot was spoken or already written.
    private static func dottedLabel(_ words: [Word], after j: Int) -> Int? {
        let spoken = j + 1
        if spoken + 1 < words.count && adjacent(words, spoken) && words[spoken].text == "dot"
            && adjacent(words, spoken + 1) && isLabel(words[spoken + 1].text) {
            return spoken + 1
        }
        let literal = j + 1
        if literal < words.count && isLabel(words[literal].text) {
            let gap = words[literal].gapBefore
            if gap == "." || gap == ". " || gap == " ." || gap == " . " { return literal }
        }
        return nil
    }

    /// label (dot label)+ , last label a known ending. A dash stays inside
    /// one label: "oleary dash aero dot com" -> oleary-aero.com.
    /// "gmail.com" counts the same as "gmail dot com".
    private static func parseDomain(_ words: [Word], from i: Int, tlds: Set<String>) -> (end: Int, text: String)? {
        guard i < words.count, isLabel(words[i].text) else { return nil }
        var j = i
        var labels = [clean(words[j].text)]
        while true {
            if let next = dottedLabel(words, after: j) {
                labels.append(clean(words[next].text))
                j = next
                continue
            }
            if j + 2 < words.count && adjacent(words, j + 1) && adjacent(words, j + 2)
                && (words[j + 1].text == "dash" || words[j + 1].text == "hyphen")
                && isLabel(words[j + 2].text) {
                labels[labels.count - 1] += "-" + clean(words[j + 2].text)
                j += 2
                continue
            }
            break
        }
        guard labels.count >= 2, let last = labels.last, tlds.contains(last) else { return nil }
        return (j + 1, labels.joined(separator: "."))
    }

    /// Local part, then "at", then a domain. One word, a spoken symbol
    /// ("first dot last", "max underscore o"), or a spelled name
    /// ("J Max O'Leary 22").
    private static func parseEmail(_ words: [Word], from i: Int) -> Span? {
        guard isNamePiece(words, i) else { return nil }
        if i > 0 && nameContinues(words, i) && isNamePiece(words, i - 1) { return nil }
        var j = i
        var local = clean(words[j].text)
        while true {
            if j + 1 < words.count && nameContinues(words, j + 1) && isNamePiece(words, j + 1) {
                j += 1
                local += clean(words[j].text)
                continue
            }
            if j + 2 < words.count && adjacent(words, j + 1) && adjacent(words, j + 2),
               let sep = symbols[words[j + 1].text], isLabel(words[j + 2].text) {
                j += 2
                local += sep + clean(words[j].text)
                continue
            }
            break
        }
        let at = j + 1
        guard at + 1 < words.count, adjacent(words, at), words[at].text == "at",
              adjacent(words, at + 1) else { return nil }
        guard let dom = parseDomain(words, from: at + 1, tlds: emailTlds) else { return nil }
        return Span(end: dom.end, rendered: local + "@" + dom.text)
    }

    private static func parseScheme(_ words: [Word], from i: Int) -> Span? {
        let scheme = words[i].text
        guard scheme == "http" || scheme == "https" else { return nil }
        var j = i + 1
        guard j < words.count, adjacent(words, j) else { return nil }
        if words[j].text == "colon" {
            guard j + 2 < words.count,
                  adjacent(words, j + 1), words[j + 1].text == "slash",
                  adjacent(words, j + 2), words[j + 2].text == "slash" else { return nil }
            j += 3
        }
        guard j < words.count, adjacent(words, j),
              let dom = parseDomain(words, from: j, tlds: emailTlds) else { return nil }
        let path = parsePath(words, from: dom.end)
        return Span(end: path?.end ?? dom.end, rendered: scheme + "://" + dom.text + (path?.text ?? ""))
    }

    private static func parseWww(_ words: [Word], from i: Int) -> Span? {
        guard words[i].text == "www", i + 2 < words.count,
              adjacent(words, i + 1), words[i + 1].text == "dot",
              adjacent(words, i + 2),
              let dom = parseDomain(words, from: i + 2, tlds: emailTlds) else { return nil }
        let path = parsePath(words, from: dom.end)
        return Span(end: path?.end ?? dom.end, rendered: "www." + dom.text + (path?.text ?? ""))
    }

    private static func parseBare(_ words: [Word], from i: Int) -> Span? {
        guard isLabel(words[i].text), !addressStop.contains(words[i].text),
              let dom = parseDomain(words, from: i, tlds: bareTlds) else { return nil }
        let path = parsePath(words, from: dom.end)
        return Span(end: path?.end ?? dom.end, rendered: dom.text + (path?.text ?? ""))
    }

    /// "slash about slash posts" -> /about/posts. A slash followed by
    /// "the" or "a" is the end of the address, not a path.
    private static func parsePath(_ words: [Word], from i: Int) -> (end: Int, text: String)? {
        var j = i
        var path = ""
        while j + 1 < words.count && adjacent(words, j) && words[j].text == "slash"
                && adjacent(words, j + 1) && isLabel(words[j + 1].text)
                && !addressStop.contains(words[j + 1].text) {
            var k = j + 1
            var seg = words[k].text
            while k + 2 < words.count && adjacent(words, k + 1) && adjacent(words, k + 2),
                  let sep = symbols[words[k + 1].text], sep != ".",
                  isLabel(words[k + 2].text), !addressStop.contains(words[k + 2].text) {
                seg += sep + words[k + 2].text
                k += 2
            }
            path += "/" + seg
            j = k + 1
        }
        guard !path.isEmpty else { return nil }
        return (j, path)
    }
}
