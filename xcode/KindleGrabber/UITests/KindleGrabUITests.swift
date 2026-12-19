import Foundation
import XCTest

/// XCUITest automation driver for `kindle-ios-rescue`.
/// Controls the installed Kindle iOS app (`com.amazon.Lassen`) over USB to:
/// 1. Search and open any book by exact ASIN (`A:<ASIN>-0`) and open its Notebook (`testOpenBookNotebook`).
/// 2. Auto-flip pages and extract lossless `pageDetails` text + UTF-8 byte offsets (`testDumpPages`).
/// 3. Jump directly from a PDOC placeholder highlight card to its reader page (`testJumpPdocHighlight`).
/// 4. Smooth-scroll the Notebook view (`testScrollNotebookDown`).
final class KindleGrabUITests: XCTestCase {
    private let kindleBundleId = "com.amazon.Lassen"

    override func setUpWithError() throws {
        continueAfterFailure = true
    }

    private func emitJSON(_ prefix: String, _ obj: [String: Any]) {
        if let data = try? JSONSerialization.data(withJSONObject: obj, options: []),
           let line = String(data: data, encoding: .utf8) {
            print("\(prefix)\(line)")
            fflush(stdout)
        }
    }

    private func parseRange(_ ident: String) -> (Int, Int)? {
        guard let rangeStart = ident.range(of: "\"start\":{\"short\":") else { return nil }
        let afterStart = ident[rangeStart.upperBound...]
        let startDigits = afterStart.prefix { $0.isNumber }
        guard let s = Int(startDigits) else { return nil }

        var e = s
        if let rangeEnd = ident.range(of: "\"end\":{\"short\":") {
            let afterEnd = ident[rangeEnd.upperBound...]
            let endDigits = afterEnd.prefix { $0.isNumber }
            if let ev = Int(endDigits) {
                e = ev
            }
        }
        return (s, e)
    }

    private func firstMatchingButton(_ app: XCUIApplication, labels: [String], identifiers: [String] = []) -> XCUIElement? {
        for ident in identifiers {
            let b = app.buttons[ident]
            if b.exists { return b }
        }
        for lbl in labels {
            let b = app.buttons[lbl]
            if b.exists { return b }
        }
        return nil
    }

    private func findSearchField(_ app: XCUIApplication) -> XCUIElement {
        let pred = NSPredicate(format: "label CONTAINS 'Kindle' OR placeholderValue CONTAINS 'Kindle'")
        let sf = app.searchFields.matching(pred).firstMatch
        return sf.exists ? sf : app.searchFields.firstMatch
    }

    private func findNode(_ s: XCUIElementSnapshot, pred: (XCUIElementSnapshot) -> Bool) -> XCUIElementSnapshot? {
        if pred(s) { return s }
        for c in s.children {
            if let hit = findNode(c, pred: pred) { return hit }
        }
        return nil
    }

    private func ensureOnSearchScreen(_ kindle: XCUIApplication) {
        for step in 0..<6 {
            if let nbClose = firstMatchingButton(
                kindle,
                labels: ["关闭笔记本", "Close Notebook"],
                identifiers: ["Notebook.close"]
            ) {
                nbClose.tap()
                usleep(500_000)
                continue
            }
            if let closeBook = firstMatchingButton(
                kindle,
                labels: ["关闭图书", "Close Book", "Back"]
            ) {
                closeBook.tap()
                usleep(900_000)
                continue
            }
            if findSearchField(kindle).exists {
                return
            }
            // Dismiss highlight action popup if present
            let delPred = NSPredicate(format: "label CONTAINS '删除标注' OR label CONTAINS 'Delete Highlight'")
            if kindle.buttons.matching(delPred).firstMatch.exists {
                kindle.coordinate(withNormalizedOffset: CGVector(dx: 0.50, dy: 0.06)).tap()
                usleep(500_000)
                continue
            }
            // If on a non-Library tab, switch to Library
            if let libBtn = firstMatchingButton(kindle, labels: ["书库", "Library"]) {
                libBtn.tap()
                usleep(700_000)
                continue
            }
            // Reveal reader toolbar (alternate y positions to avoid landing on a highlight)
            let tapY = step % 2 == 0 ? 0.35 : 0.72
            kindle.coordinate(withNormalizedOffset: CGVector(dx: 0.50, dy: tapY)).tap()
            usleep(700_000)
        }
    }

    /// Auto-flip forward through the currently open Kindle book and emit lossless `pageDetails` JSON lines.
    func testDumpPages() throws {
        let env = ProcessInfo.processInfo.environment
        let maxEnd = Int(env["KINDLE_MAX_END"] ?? "") ?? 10_000_000
        let maxPages = Int(env["KINDLE_MAX_PAGES"] ?? "") ?? 2000

        let kindle = XCUIApplication(bundleIdentifier: kindleBundleId)
        kindle.activate()
        usleep(400_000)

        let pred = NSPredicate(format: "identifier BEGINSWITH 'pageDetails:'")
        let pageQuery = kindle.descendants(matching: .any).matching(pred)
        let swipeFrom = kindle.coordinate(withNormalizedOffset: CGVector(dx: 0.85, dy: 0.50))
        let swipeTo = kindle.coordinate(withNormalizedOffset: CGVector(dx: 0.15, dy: 0.50))

        var lastIdent = ""
        var stuckCount = 0
        var missingCount = 0
        var pageCount = 0

        for _ in 0..<maxPages {
            let el = pageQuery.firstMatch
            if el.exists {
                missingCount = 0
                let ident = el.identifier
                if ident != lastIdent && !ident.isEmpty {
                    stuckCount = 0
                    lastIdent = ident
                    pageCount += 1
                    let valText = (el.value as? String) ?? ""
                    let lblText = el.label
                    let text = valText.count >= lblText.count ? valText : lblText

                    emitJSON("KINDLE_PAGE_JSON:", [
                        "page": pageCount,
                        "identifier": ident,
                        "text": text,
                    ])

                    if let (_, endPos) = parseRange(ident) {
                        if pageCount % 25 == 0 {
                            print("KINDLE_PROGRESS:page=\(pageCount),end=\(endPos)")
                            fflush(stdout)
                        }
                        if endPos >= maxEnd {
                            print("KINDLE_STATUS:REACHED_MAX_END:\(endPos)")
                            fflush(stdout)
                            break
                        }
                    }
                } else {
                    stuckCount += 1
                    if stuckCount == 2 || stuckCount == 4 {
                        kindle.coordinate(withNormalizedOffset: CGVector(dx: 0.50, dy: 0.06)).tap()
                        usleep(200_000)
                    }
                    if stuckCount >= 8 {
                        print("KINDLE_STATUS:END_OF_BOOK_OR_STUCK")
                        fflush(stdout)
                        break
                    }
                }
            } else {
                missingCount += 1
                if missingCount == 3 {
                    kindle.coordinate(withNormalizedOffset: CGVector(dx: 0.50, dy: 0.06)).tap()
                    usleep(200_000)
                }
                if missingCount >= 12 {
                    print("KINDLE_STATUS:TOO_MANY_MISSING_PAGES")
                    fflush(stdout)
                    break
                }
            }

            swipeFrom.press(forDuration: 0.02, thenDragTo: swipeTo, withVelocity: .fast, thenHoldForDuration: 0.0)
            usleep(180_000)
        }

        print("KINDLE_STATUS:FINISHED_PAGES:\(pageCount)")
        fflush(stdout)
    }

    /// Search a book by query, open it by exact `A:<ASIN>` identifier, and open its Notebook.
    func testOpenBookNotebook() throws {
        let env = ProcessInfo.processInfo.environment
        guard let asin = env["KINDLE_ASIN"], !asin.isEmpty,
              let query = env["KINDLE_QUERY"], !query.isEmpty else {
            XCTFail("Missing KINDLE_ASIN or KINDLE_QUERY")
            return
        }

        let kindle = XCUIApplication(bundleIdentifier: kindleBundleId)
        kindle.activate()
        usleep(400_000)

        ensureOnSearchScreen(kindle)

        if let clearBtn = firstMatchingButton(kindle, labels: ["清除文本", "Clear text"]) {
            clearBtn.tap()
            usleep(300_000)
        }

        let sf = findSearchField(kindle)
        guard sf.waitForExistence(timeout: 5.0) else {
            print("KINDLE_OPEN_FAIL:\(asin):NO_SEARCH_FIELD")
            fflush(stdout)
            XCTFail("No search field")
            return
        }
        sf.tap()
        usleep(300_000)
        if let clearBtn = firstMatchingButton(kindle, labels: ["清除文本", "Clear text"]) {
            clearBtn.tap()
            usleep(250_000)
        }
        sf.typeText("\(query)\n")
        usleep(1_400_000)

        let bookBtn = kindle.buttons
            .matching(NSPredicate(format: "identifier BEGINSWITH %@", "A:\(asin)")).firstMatch
        guard bookBtn.waitForExistence(timeout: 6.0) else {
            print("KINDLE_OPEN_FAIL:\(asin):BOOK_NOT_FOUND")
            fflush(stdout)
            XCTFail("Book not found: \(asin)")
            return
        }
        bookBtn.tap()
        usleep(2_000_000)

        let nbPred = NSPredicate(format: "label == '注释' OR label == 'Notes' OR label == 'Notebook'")
        let nbBtn = kindle.buttons.matching(nbPred).firstMatch
        if !nbBtn.exists {
            kindle.coordinate(withNormalizedOffset: CGVector(dx: 0.50, dy: 0.35)).tap()
            usleep(700_000)
        }
        if !nbBtn.waitForExistence(timeout: 4.0) {
            usleep(1_200_000)
            kindle.coordinate(withNormalizedOffset: CGVector(dx: 0.50, dy: 0.72)).tap()
            usleep(700_000)
        }
        guard nbBtn.waitForExistence(timeout: 4.0) else {
            print("KINDLE_OPEN_FAIL:\(asin):NO_NOTEBOOK_BTN")
            fflush(stdout)
            XCTFail("No notebook button")
            return
        }
        nbBtn.tap()
        usleep(1_200_000)

        print("KINDLE_OPEN_OK:\(asin)")
        fflush(stdout)
    }

    /// Smooth-scroll the currently open Notebook view downward by `KINDLE_SCROLLS` drags,
    /// or until `KINDLE_TARGET_PCT` (1..100) is reached.
    func testScrollNotebookDown() throws {
        let env = ProcessInfo.processInfo.environment
        let scrolls = Int(env["KINDLE_SCROLLS"] ?? "") ?? 4
        let targetPct = Int(env["KINDLE_TARGET_PCT"] ?? "") ?? 0

        let kindle = XCUIApplication(bundleIdentifier: kindleBundleId)
        kindle.activate()
        usleep(300_000)

        let dragStart = kindle.coordinate(withNormalizedOffset: CGVector(dx: 0.50, dy: 0.80))
        let dragEnd = kindle.coordinate(withNormalizedOffset: CGVector(dx: 0.50, dy: 0.18))

        func readPct() -> (Int, String) {
            if let root = try? kindle.snapshot(),
               let sb = findNode(root, pred: {
                   $0.label.contains("垂直滚动条") || $0.label.lowercased().contains("vertical scroll bar")
               }) {
                let s = (sb.value as? String) ?? ""
                let digits = s.filter { $0.isNumber }
                return (Int(digits) ?? -1, s)
            }
            return (-1, "")
        }

        if targetPct > 0 {
            var cur = readPct()
            var steps = 0
            while cur.0 < targetPct && cur.0 < 100 && steps < 60 {
                let gap = targetPct - max(0, cur.0)
                let burst = gap > 20 ? 3 : (gap > 8 ? 2 : 1)
                for _ in 0..<burst {
                    dragStart.press(forDuration: 0.02, thenDragTo: dragEnd, withVelocity: .fast, thenHoldForDuration: 0.0)
                    usleep(140_000)
                    steps += 1
                }
                usleep(180_000)
                let next = readPct()
                if next.0 == cur.0 && next.0 >= 98 {
                    cur = next
                    break
                }
                cur = next
            }
            print("KINDLE_SCROLL_OK:\(cur.1)")
            fflush(stdout)
            return
        }

        for _ in 0..<scrolls {
            dragStart.press(forDuration: 0.02, thenDragTo: dragEnd, withVelocity: .fast, thenHoldForDuration: 0.0)
            usleep(120_000)
        }

        print("KINDLE_SCROLL_OK:\(readPct().1)")
        fflush(stdout)
    }

    /// Tap the first highlight card in a PDOC Notebook to jump to its exact reader page and capture `pageDetails`.
    func testJumpPdocHighlight() throws {
        let env = ProcessInfo.processInfo.environment
        let asin = env["KINDLE_ASIN"] ?? ""
        let title = env["KINDLE_TITLE"] ?? asin

        let kindle = XCUIApplication(bundleIdentifier: kindleBundleId)
        kindle.activate()
        usleep(400_000)

        kindle.coordinate(withNormalizedOffset: CGVector(dx: 0.50, dy: 0.30)).tap()
        usleep(1_800_000)
        if kindle.buttons["Notebook.close"].exists {
            kindle.coordinate(withNormalizedOffset: CGVector(dx: 0.50, dy: 0.38)).tap()
            usleep(1_800_000)
        }

        let pagePred = NSPredicate(format: "identifier BEGINSWITH 'pageDetails:'")
        let swipeFrom = kindle.coordinate(withNormalizedOffset: CGVector(dx: 0.85, dy: 0.50))
        let swipeTo = kindle.coordinate(withNormalizedOffset: CGVector(dx: 0.15, dy: 0.50))

        for pIdx in 0..<2 {
            let pel = kindle.descendants(matching: .any).matching(pagePred).firstMatch
            if pel.exists {
                let valText = (pel.value as? String) ?? ""
                let lblText = pel.label
                let txt = valText.count >= lblText.count ? valText : lblText
                emitJSON("KINDLE_PDOC_PAGE:", [
                    "asin": asin,
                    "title": title,
                    "page": pIdx + 1,
                    "identifier": pel.identifier,
                    "text": txt,
                ])
            }
            if pIdx == 0 {
                swipeFrom.press(forDuration: 0.02, thenDragTo: swipeTo, withVelocity: .fast, thenHoldForDuration: 0.0)
                usleep(500_000)
            }
        }
        print("KINDLE_PDOC_OK:\(asin)")
        fflush(stdout)
    }
}
