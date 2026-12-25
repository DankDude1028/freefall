package com.foldharness.app.accessibility

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Rect
import android.os.Build
import android.os.Bundle
import android.util.Log
import android.view.Display
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import com.foldharness.app.overlay.HudState
import com.foldharness.app.overlay.OverlayBus
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.withTimeoutOrNull
import java.io.File
import java.io.FileOutputStream
import java.util.Locale
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicLong
import java.util.concurrent.atomic.AtomicReference

/**
 * High-accuracy Android counterpart to Freefall PC's `uia.py` + `executor.py` + `monitor.py`.
 *
 * Key accuracy upgrades over naive `rootInActiveWindow`:
 *  1. Multi-window targeting via `service.windows`: skips Freefall's own Floating HUD / Activity
 *     window and always inspects the foreground target app (or active Android permission/system dialog).
 *  2. Recursive descendant label aggregation: merges child TextViews/contentDescriptions into
 *     clickable ViewGroups (critical on Samsung One UI, Jetpack Compose, Chrome, and RecyclerViews).
 *  3. Spatial deduplication (8px grid) + Freefall priority ranking (focused > input > btn/switch/tab > item)
 *     + visual Y-row-grouped `VISIBLE_TEXT`.
 *  4. Reliable `typeIntoElementById`: taps to focus, waits for dynamic search-bar EditTexts to
 *     materialize, resolves `FOCUS_INPUT`, falls back to clipboard paste if `ACTION_SET_TEXT` fails,
 *     and dispatches `ACTION_IME_ENTER` (API 30+) when `enter = true`.
 *  5. Safe physical touch override: only triggers during active cross-app `ACTING` outside Freefall.
 */
class FreefallAccessibilityService : AccessibilityService() {

    override fun onServiceConnected() {
        super.onServiceConnected()
        instanceRef.set(this)
        _isConnected.value = true
        Log.i(TAG, "FreefallAccessibilityService connected")
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        if (event == null) return
        when (event.eventType) {
            AccessibilityEvent.TYPE_TOUCH_INTERACTION_START -> {
                if (agentDispatchingGesture.get()) return
                // Only trigger physical override when Freefall is actively executing cross-app UI gestures
                // AND we are past the post-button-tap grace window AND foreground isn't Freefall itself.
                val hudState = OverlayBus.state.value.hudState
                val sinceStart = System.currentTimeMillis() - lastCrossAppActionMs.get()
                val activePkg = rootInActiveWindow?.packageName?.toString().orEmpty()
                if (hudState == HudState.ACTING && sinceStart in 450L..30_000L && activePkg != packageName) {
                    onPhysicalTouchOverride?.invoke()
                }
            }
            AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED -> {
                val pkg = event.packageName?.toString().orEmpty()
                if (pkg.isNotBlank() && pkg != packageName && !isInputMethodPackage(pkg)) {
                    lastForegroundPackage.set(pkg)
                }
            }
        }
    }

    override fun onInterrupt() {
        Log.w(TAG, "FreefallAccessibilityService interrupted")
    }

    override fun onDestroy() {
        instanceRef.compareAndSet(this, null)
        _isConnected.value = false
        super.onDestroy()
    }

    /**
     * Resolves the true target application (or permission/system dialog) window root,
     * explicitly ignoring Freefall's own overlay/activity windows and soft keyboards.
     */
    private fun resolveTargetRoot(allowOwnPackageFallback: Boolean = false): Pair<AccessibilityNodeInfo?, String> {
        val allWindows = runCatching { windows }.getOrNull().orEmpty()
        if (allWindows.isNotEmpty()) {
            // Sort highest visual z-order first
            val sorted = allWindows.sortedByDescending { it.layer }

            // 1. Prefer visible Android permission/system confirmation dialogs above apps
            val systemDialog = sorted.firstOrNull { win ->
                val root = runCatching { win.root }.getOrNull() ?: return@firstOrNull false
                val pkg = root.packageName?.toString().orEmpty()
                win.type == AccessibilityWindowInfo.TYPE_APPLICATION &&
                    pkg != packageName &&
                    isPermissionOrDialogPackage(pkg)
            }
            if (systemDialog != null) {
                val r = runCatching { systemDialog.root }.getOrNull()
                if (r != null) return r to r.packageName?.toString().orEmpty()
            }

            // 2. Highest-layer non-Freefall TYPE_APPLICATION window
            val targetAppWin = sorted.firstOrNull { win ->
                if (win.type != AccessibilityWindowInfo.TYPE_APPLICATION) return@firstOrNull false
                val root = runCatching { win.root }.getOrNull() ?: return@firstOrNull false
                val pkg = root.packageName?.toString().orEmpty()
                pkg.isNotBlank() && pkg != packageName && !isInputMethodPackage(pkg)
            }
            if (targetAppWin != null) {
                val r = runCatching { targetAppWin.root }.getOrNull()
                if (r != null) return r to r.packageName?.toString().orEmpty()
            }
        }

        val activeRoot = rootInActiveWindow
        val activePkg = activeRoot?.packageName?.toString().orEmpty()
        if (activeRoot != null && (allowOwnPackageFallback || activePkg != packageName)) {
            return activeRoot to activePkg
        }
        return null to lastForegroundPackage.get().ifBlank { "unknown" }
    }

    fun captureUiSnapshot(maxElements: Int = 70): AndroidUiSnapshot {
        val dm = resources.displayMetrics
        val sw = dm.widthPixels.coerceAtLeast(1)
        val sh = dm.heightPixels.coerceAtLeast(1)

        val (root, resolvedPkg) = resolveTargetRoot(allowOwnPackageFallback = false)
        if (root == null) {
            val emptySnap = AndroidUiSnapshot(
                packageName = resolvedPkg.ifBlank { "unknown" },
                windowTitle = "",
                screenWidth = sw,
                screenHeight = sh,
                elements = emptyList(),
                visibleText = ""
            )
            _lastSnapshot.value = emptySnap
            return emptySnap
        }

        val pkg = resolvedPkg.ifBlank { lastForegroundPackage.get() }
        data class RawControl(
            val node: AccessibilityNodeInfo,
            val role: String,
            val label: String,
            val value: String,
            val resourceId: String,
            val rect: UiRect,
            val clickable: Boolean,
            val editable: Boolean,
            val scrollable: Boolean,
            val focused: Boolean,
            val isPassword: Boolean,
            val checked: Boolean?,
            val priority: Int
        )
        data class RawText(val text: String, val cx: Int, val cy: Int, val left: Int, val right: Int)

        val rawControls = mutableListOf<RawControl>()
        val rawTexts = mutableListOf<RawText>()
        val seenControlKeys = HashSet<String>()
        var nodesVisited = 0

        fun walk(node: AccessibilityNodeInfo, depth: Int, insideInteractiveParent: Boolean) {
            if (depth > 32 || nodesVisited > 1_200) return
            nodesVisited++
            if (!node.isVisibleToUser) return

            val rect = Rect()
            node.getBoundsInScreen(rect)
            val validBounds = rect.width() >= 6 && rect.height() >= 6 &&
                rect.right > 0 && rect.bottom > 0 && rect.left < sw && rect.top < sh

            val ownText = cleanText(node.text?.toString(), 96)
            val ownDesc = cleanText(node.contentDescription?.toString(), 96)
            val ownHint = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                cleanText(node.hintText?.toString(), 64)
            } else ""
            val stateDesc = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                cleanText(node.stateDescription?.toString(), 32)
            } else ""
            val resId = node.viewIdResourceName?.substringAfterLast("/") ?: ""

            val isPassword = node.isPassword ||
                resId.contains("password", ignoreCase = true) ||
                ownHint.contains("password", ignoreCase = true)

            val isEditable = node.isEditable ||
                node.className?.toString()?.contains("EditText", ignoreCase = true) == true
            val isCheckable = node.isCheckable
            val isClickable = node.isClickable || node.isLongClickable
            val isScrollable = node.isScrollable
            val interactive = isClickable || isEditable || isCheckable

            // For non-editable clickable containers (Samsung One UI rows, Compose buttons, RecyclerView cards),
            // aggregate readable descendant labels when the container itself has no direct text/desc!
            val aggregatedChildLabel = if (interactive && !isEditable && ownText.isBlank() && ownDesc.isBlank()) {
                collectDescendantLabel(node)
            } else ""

            val label = when {
                isPassword -> "[PASSWORD]"
                isEditable -> ownHint.ifBlank { ownDesc }.ifBlank { humanizeResId(resId) }.ifBlank { ownText }
                ownText.isNotBlank() && ownDesc.isNotBlank() && !ownDesc.equals(ownText, ignoreCase = true) ->
                    if (ownText.length >= ownDesc.length) ownText else ownDesc
                ownText.isNotBlank() -> ownText
                ownDesc.isNotBlank() -> ownDesc
                aggregatedChildLabel.isNotBlank() -> aggregatedChildLabel
                ownHint.isNotBlank() -> ownHint
                resId.isNotBlank() -> humanizeResId(resId)
                else -> ""
            }

            val currentValue = when {
                isPassword -> ""
                isEditable -> ownText
                stateDesc.isNotBlank() && !label.contains(stateDesc, ignoreCase = true) -> stateDesc
                else -> ""
            }

            var addedThisNode = false
            if (validBounds && (interactive || (isScrollable && label.isNotBlank()))) {
                val role = classifyRole(node, isEditable, isCheckable)
                // Skip huge unlabeled full-screen background containers that would swallow everything
                val coversWholeScreen = rect.width() >= (sw * 0.96f) && rect.height() >= (sh * 0.85f)
                val skipUnlabeledWrapper = label.isBlank() && !isEditable && !node.isFocused
                val skipFullScreenBg = coversWholeScreen && !isEditable && role != "scroll"

                if (!skipUnlabeledWrapper && !skipFullScreenBg) {
                    val cx = rect.centerX().coerceIn(0, sw - 1)
                    val cy = rect.centerY().coerceIn(0, sh - 1)
                    val dedupKey = "$role|${label.lowercase(Locale.US)}|${cx / 8}|${cy / 8}"
                    if (seenControlKeys.add(dedupKey)) {
                        @Suppress("DEPRECATION")
                        val checkedState = if (isCheckable) node.isChecked else null
                        var priority = 50
                        if (node.isFocused) priority += 100
                        when (role) {
                            "input" -> priority += 48
                            "btn", "switch", "tab" -> priority += 36
                            "item" -> priority += 22
                            "scroll" -> priority -= 12
                        }
                        if (label.isNotBlank()) priority += 12

                        rawControls.add(
                            RawControl(
                                node = node,
                                role = role,
                                label = label.ifBlank { role },
                                value = currentValue,
                                resourceId = resId,
                                rect = UiRect(rect.left, rect.top, rect.right, rect.bottom),
                                clickable = isClickable,
                                editable = isEditable,
                                scrollable = isScrollable,
                                focused = node.isFocused,
                                isPassword = isPassword,
                                checked = checkedState,
                                priority = priority
                            )
                        )
                        addedThisNode = true
                    }
                }
            }

            // Collect visible read-only text (skip duplicates already folded into an interactive parent)
            if (validBounds && !isPassword && ownText.isNotBlank() && !interactive && !insideInteractiveParent) {
                rawTexts.add(RawText(ownText.take(120), rect.centerX(), rect.centerY(), rect.left, rect.right))
            } else if (validBounds && !isPassword && ownText.isNotBlank() && !interactive && rawTexts.size < 48) {
                // Keep concise visible text even if inside container, deduped in row-grouping below
                rawTexts.add(RawText(ownText.take(120), rect.centerX(), rect.centerY(), rect.left, rect.right))
            }

            // If we already aggregated all child labels for a simple non-scrollable leaf button/row,
            // still descend to catch nested interactive controls (like a toggle switch inside a settings row!)
            for (i in 0 until node.childCount) {
                val child = node.getChild(i) ?: continue
                walk(child, depth + 1, insideInteractiveParent || addedThisNode)
            }
        }

        walk(root, 0, insideInteractiveParent = false)

        // Rank & select top interactive controls, then sort visually top-to-bottom, left-to-right (like uia.py!)
        val topControls = rawControls
            .sortedWith(compareByDescending<RawControl> { it.priority }.thenBy { it.rect.centerY / 24 }.thenBy { it.rect.centerX })
            .take(maxElements)
            .sortedWith(compareBy<RawControl> { if (it.role == "scroll") 1 else 0 }.thenBy { it.rect.centerY / 24 }.thenBy { it.rect.centerX })

        val elements = mutableListOf<AndroidUiElement>()
        val nodeCache = mutableMapOf<Int, AccessibilityNodeInfo>()
        topControls.forEachIndexed { idx, ctrl ->
            val id = idx + 1
            elements.add(
                AndroidUiElement(
                    id = id,
                    role = ctrl.role,
                    label = ctrl.label,
                    resourceId = ctrl.resourceId,
                    bounds = ctrl.rect,
                    clickable = ctrl.clickable,
                    editable = ctrl.editable,
                    scrollable = ctrl.scrollable,
                    focused = ctrl.focused,
                    isPassword = ctrl.isPassword,
                    checked = ctrl.checked,
                    value = ctrl.value
                )
            )
            nodeCache[id] = ctrl.node
        }

        // Group visible text by visual Y-row (1:1 port of uia.py:168-186)
        val sortedTexts = rawTexts
            .distinctBy { "${it.text.lowercase(Locale.US)}|${it.cy / 16}" }
            .sortedWith(compareBy<RawText> { it.cy / 24 }.thenBy { it.cx })
            .take(48)
        val rows = mutableListOf<MutableList<RawText>>()
        for (t in sortedTexts) {
            val lastRow = rows.lastOrNull()
            if (lastRow != null && kotlin.math.abs(t.cy - lastRow.first().cy) <= 22) {
                lastRow.add(t)
            } else {
                rows.add(mutableListOf(t))
            }
        }
        val visibleText = rows.take(22).joinToString("\n") { row ->
            row.sortedBy { it.cx }.joinToString(" | ") { it.text }
        }
        val title = rows.firstOrNull()?.firstOrNull()?.text.orEmpty()

        lastNodeMap = nodeCache
        val snap = AndroidUiSnapshot(
            packageName = pkg,
            windowTitle = title,
            screenWidth = sw,
            screenHeight = sh,
            elements = elements,
            visibleText = visibleText
        )
        _lastSnapshot.value = snap
        Log.d(TAG, "Captured UIA snapshot: pkg=$pkg elements=${elements.size} title='$title'")
        return snap
    }

    /**
     * Recursively collects readable text/contentDescription labels from non-interactive descendants
     * of a clickable container (e.g., Settings row LinearLayout -> title TextView + summary TextView).
     */
    private fun collectDescendantLabel(container: AccessibilityNodeInfo): String {
        val parts = LinkedHashSet<String>()
        var scanned = 0
        fun recurse(node: AccessibilityNodeInfo, depth: Int) {
            if (depth > 5 || scanned > 24 || parts.size >= 3) return
            for (i in 0 until node.childCount) {
                if (scanned > 24 || parts.size >= 3) return
                val child = node.getChild(i) ?: continue
                scanned++
                if (!child.isVisibleToUser) continue
                // Don't swallow labels belonging to distinct nested clickable buttons (except switches)
                val nestedButton = (child.isClickable || child.isEditable) && !child.isCheckable
                if (nestedButton) continue

                val t = cleanText(child.text?.toString(), 48)
                val d = cleanText(child.contentDescription?.toString(), 48)
                val piece = t.ifBlank { d }
                if (piece.isNotBlank() && !child.isPassword) {
                    parts.add(piece)
                }
                recurse(child, depth + 1)
            }
        }
        recurse(container, 0)
        return parts.joinToString(" · ").take(72)
    }

    suspend fun tapCoordinates(x: Float, y: Float, durationMs: Long = 55L): Boolean {
        lastCrossAppActionMs.set(System.currentTimeMillis())
        val path = Path().apply { moveTo(x, y) }
        val stroke = GestureDescription.StrokeDescription(path, 0L, durationMs)
        return dispatchGestureAwait(GestureDescription.Builder().addStroke(stroke).build())
    }

    suspend fun tapNormalized(nx: Int, ny: Int, longPress: Boolean = false): Pair<Boolean, Pair<Int, Int>> {
        val dm = resources.displayMetrics
        val px = (nx.coerceIn(0, 1000) / 1000f * dm.widthPixels).toInt()
        val py = (ny.coerceIn(0, 1000) / 1000f * dm.heightPixels).toInt()
        val ok = tapCoordinates(px.toFloat(), py.toFloat(), if (longPress) 550L else 55L)
        return ok to (px to py)
    }

    suspend fun tapElementById(id: Int, longPress: Boolean = false): Pair<Boolean, AndroidUiElement?> {
        val el = _lastSnapshot.value?.getById(id) ?: return false to null
        val node = lastNodeMap[id]
        lastCrossAppActionMs.set(System.currentTimeMillis())

        // Refresh live node bounds in case list scrolled slightly since snapshot
        var cx = el.bounds.centerX.toFloat()
        var cy = el.bounds.centerY.toFloat()
        if (node != null && runCatching { node.refresh() }.getOrDefault(false)) {
            val fresh = Rect()
            node.getBoundsInScreen(fresh)
            if (fresh.width() >= 6 && fresh.height() >= 6) {
                cx = fresh.centerX().toFloat()
                cy = fresh.centerY().toFloat()
            }
        }

        // Prefer direct gesture tap at exact center so WebViews, Jetpack Compose, and custom canvases always respond
        val ok = tapCoordinates(cx, cy, if (longPress) 550L else 55L)
        if (!ok && node != null) {
            val action = if (longPress) AccessibilityNodeInfo.ACTION_LONG_CLICK else AccessibilityNodeInfo.ACTION_CLICK
            return runCatching { node.performAction(action) }.getOrDefault(false) to el
        }
        return ok to el
    }

    /**
     * High-reliability Android typing into `#id`:
     *  1. Focuses target via tap + ACTION_CLICK/ACTION_FOCUS
     *  2. Waits 180ms so dynamic search bars (Chrome omnibox, Settings Search, YouTube Search)
     *     materialize their real `EditText`
     *  3. Resolves live focused input node (`FOCUS_INPUT`) or editable descendant
     *  4. Sets text via `ACTION_SET_TEXT` (with Clipboard + `ACTION_PASTE` fallback)
     *  5. When `enter = true`, dispatches API 30+ `ACTION_IME_ENTER` (or taps visible Search/Go button)
     */
    suspend fun typeIntoElementById(
        id: Int,
        text: String,
        clear: Boolean = true,
        enter: Boolean = false
    ): Pair<Boolean, AndroidUiElement?> {
        val el = _lastSnapshot.value?.getById(id) ?: return false to null
        val originalNode = lastNodeMap[id]
        lastCrossAppActionMs.set(System.currentTimeMillis())

        // Step 1: Focus / open the field (tapping a collapsed search bar often opens a fresh EditText!)
        tapCoordinates(el.bounds.centerX.toFloat(), el.bounds.centerY.toFloat(), 45L)
        if (originalNode != null) {
            runCatching { originalNode.performAction(AccessibilityNodeInfo.ACTION_FOCUS) }
        }
        delay(180L)

        // Step 2: Resolve the live editable target node
        val (freshRoot, _) = resolveTargetRoot(allowOwnPackageFallback = false)
        val focusedInput = runCatching {
            freshRoot?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
        }.getOrNull()?.takeIf { it.isEditable }

        val refreshedOrig = originalNode?.takeIf { runCatching { it.refresh() }.getOrDefault(false) }
        val editableDescendant = refreshedOrig?.let { findEditableDescendant(it) }
        val firstEditableInWindow = if (focusedInput == null && editableDescendant == null) {
            freshRoot?.let { findEditableDescendant(it) }
        } else null

        val targetNode = focusedInput
            ?: refreshedOrig?.takeIf { it.isEditable }
            ?: editableDescendant
            ?: firstEditableInWindow
            ?: originalNode
            ?: return false to el

        val existing = targetNode.text?.toString().orEmpty()
        val finalText = if (clear) text else (existing + text)
        val args = Bundle().apply {
            putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, finalText)
        }
        var ok = runCatching { targetNode.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args) }.getOrDefault(false)

        // Clipboard paste fallback for custom WebView/Compose inputs that reject ACTION_SET_TEXT
        if (!ok) {
            ok = runCatching {
                val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                cm.setPrimaryClip(ClipData.newPlainText("FreefallInput", finalText))
                targetNode.performAction(AccessibilityNodeInfo.ACTION_PASTE)
            }.getOrDefault(false)
        }

        // Step 3: Submit Enter / Search IME action when requested
        if (ok && enter) {
            delay(90L)
            var submitted = false
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                submitted = runCatching {
                    targetNode.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)
                }.getOrDefault(false)
            }
            if (!submitted) {
                // Fallback: look for a visible Search / Go / Submit / Done button in the active window
                val submitBtn = freshRoot?.let { findSubmitButton(it) }
                if (submitBtn != null) {
                    val r = Rect()
                    submitBtn.getBoundsInScreen(r)
                    if (r.width() >= 6 && r.height() >= 6) {
                        tapCoordinates(r.centerX().toFloat(), r.centerY().toFloat(), 45L)
                    } else {
                        runCatching { submitBtn.performAction(AccessibilityNodeInfo.ACTION_CLICK) }
                    }
                }
            }
        }

        return ok to el
    }

    private fun findEditableDescendant(root: AccessibilityNodeInfo, depth: Int = 0): AccessibilityNodeInfo? {
        if (depth > 14) return null
        if (root.isVisibleToUser && root.isEditable) return root
        for (i in 0 until root.childCount) {
            val child = root.getChild(i) ?: continue
            val found = findEditableDescendant(child, depth + 1)
            if (found != null) return found
        }
        return null
    }

    private fun findSubmitButton(root: AccessibilityNodeInfo, depth: Int = 0): AccessibilityNodeInfo? {
        if (depth > 14) return null
        val label = (root.contentDescription?.toString() ?: root.text?.toString() ?: "").trim().lowercase(Locale.US)
        if (root.isVisibleToUser && root.isClickable && !root.isEditable &&
            label in setOf("search", "go", "submit", "done", "enter")
        ) {
            return root
        }
        for (i in 0 until root.childCount) {
            val child = root.getChild(i) ?: continue
            val found = findSubmitButton(child, depth + 1)
            if (found != null) return found
        }
        return null
    }

    suspend fun scrollScreen(direction: String): Boolean {
        lastCrossAppActionMs.set(System.currentTimeMillis())
        val dm = resources.displayMetrics
        val cx = dm.widthPixels * 0.5f
        // Stay cleanly inside 24%..76% vertical / 20%..80% horizontal so we never trigger system edge gestures!
        val topY = dm.heightPixels * 0.26f
        val botY = dm.heightPixels * 0.74f
        val leftX = dm.widthPixels * 0.20f
        val rightX = dm.widthPixels * 0.80f
        val cy = dm.heightPixels * 0.5f
        val (x1, y1, x2, y2) = when (direction.lowercase(Locale.US)) {
            "down" -> listOf(cx, botY, cx, topY)
            "up" -> listOf(cx, topY, cx, botY)
            "left" -> listOf(rightX, cy, leftX, cy)
            "right" -> listOf(leftX, cy, rightX, cy)
            else -> listOf(cx, botY, cx, topY)
        }
        return dragCoordinates(x1, y1, x2, y2, 280L)
    }

    suspend fun dragNormalized(x1: Int, y1: Int, x2: Int, y2: Int, durationMs: Long = 320L): Boolean {
        lastCrossAppActionMs.set(System.currentTimeMillis())
        val dm = resources.displayMetrics
        return dragCoordinates(
            nx1 = x1.coerceIn(0, 1000) / 1000f * dm.widthPixels,
            ny1 = y1.coerceIn(0, 1000) / 1000f * dm.heightPixels,
            nx2 = x2.coerceIn(0, 1000) / 1000f * dm.widthPixels,
            ny2 = y2.coerceIn(0, 1000) / 1000f * dm.heightPixels,
            durationMs = durationMs
        )
    }

    private suspend fun dragCoordinates(
        nx1: Float,
        ny1: Float,
        nx2: Float,
        ny2: Float,
        durationMs: Long
    ): Boolean {
        val path = Path().apply {
            moveTo(nx1, ny1)
            lineTo(nx2, ny2)
        }
        val stroke = GestureDescription.StrokeDescription(path, 0L, durationMs)
        return dispatchGestureAwait(GestureDescription.Builder().addStroke(stroke).build())
    }

    fun performNav(action: String): Boolean {
        lastCrossAppActionMs.set(System.currentTimeMillis())
        val code = when (action.lowercase(Locale.US)) {
            "back" -> GLOBAL_ACTION_BACK
            "home" -> GLOBAL_ACTION_HOME
            "recents" -> GLOBAL_ACTION_RECENTS
            "notifications" -> GLOBAL_ACTION_NOTIFICATIONS
            "quick_settings" -> GLOBAL_ACTION_QUICK_SETTINGS
            else -> return false
        }
        return performGlobalAction(code)
    }

    /**
     * Captures a live screenshot via Android API 30+ `AccessibilityService.takeScreenshot`,
     * optionally stamping Freefall's 0..1000 precision coordinate grid for VLM visual grounding.
     */
    suspend fun captureScreenshotToFile(outputFile: File, drawRulerGrid: Boolean = true): Result<File> {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
            return Result.failure(UnsupportedOperationException("Screenshot requires Android 11+"))
        }
        val deferred = CompletableDeferred<Result<File>>()
        takeScreenshot(
            Display.DEFAULT_DISPLAY,
            mainExecutor,
            object : TakeScreenshotCallback {
                override fun onSuccess(screenshot: ScreenshotResult) {
                    val res = runCatching {
                        val hwBuf = screenshot.hardwareBuffer
                        val bmp = Bitmap.wrapHardwareBuffer(hwBuf, screenshot.colorSpace)
                            ?.copy(Bitmap.Config.ARGB_8888, true)
                        hwBuf.close()
                        requireNotNull(bmp) { "Failed to decode screenshot bitmap" }
                        if (drawRulerGrid) {
                            drawPrecisionRuler(bmp)
                        }
                        outputFile.parentFile?.mkdirs()
                        FileOutputStream(outputFile).use { fos ->
                            bmp.compress(Bitmap.CompressFormat.JPEG, 82, fos)
                        }
                        bmp.recycle()
                        outputFile
                    }
                    deferred.complete(res)
                }

                override fun onFailure(errorCode: Int) {
                    deferred.complete(Result.failure(IllegalStateException("takeScreenshot failed code=$errorCode")))
                }
            }
        )
        return withTimeoutOrNull(3_000L) { deferred.await() }
            ?: Result.failure(IllegalStateException("takeScreenshot timed out"))
    }

    private fun drawPrecisionRuler(bitmap: Bitmap) {
        val canvas = Canvas(bitmap)
        val linePaint = Paint().apply {
            color = Color.argb(65, 56, 189, 248)
            strokeWidth = 2f
            style = Paint.Style.STROKE
        }
        val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.argb(190, 94, 234, 212)
            textSize = 24f
        }
        for (step in 100..900 step 100) {
            val x = bitmap.width * (step / 1000f)
            val y = bitmap.height * (step / 1000f)
            canvas.drawLine(x, 0f, x, bitmap.height.toFloat(), linePaint)
            canvas.drawLine(0f, y, bitmap.width.toFloat(), y, linePaint)
            canvas.drawText("$step", x + 4f, 28f, textPaint)
            canvas.drawText("$step", 6f, y - 4f, textPaint)
        }
    }

    private suspend fun dispatchGestureAwait(gesture: GestureDescription): Boolean {
        val deferred = CompletableDeferred<Boolean>()
        agentDispatchingGesture.set(true)
        val dispatched = dispatchGesture(
            gesture,
            object : GestureResultCallback() {
                override fun onCompleted(gestureDescription: GestureDescription?) {
                    agentDispatchingGesture.set(false)
                    deferred.complete(true)
                }

                override fun onCancelled(gestureDescription: GestureDescription?) {
                    agentDispatchingGesture.set(false)
                    deferred.complete(false)
                }
            },
            null
        )
        if (!dispatched) {
            agentDispatchingGesture.set(false)
            return false
        }
        return withTimeoutOrNull(2_500L) { deferred.await() } ?: false
    }

    private fun classifyRole(
        node: AccessibilityNodeInfo,
        isEditable: Boolean,
        isCheckable: Boolean
    ): String {
        val cls = node.className?.toString()?.lowercase(Locale.US).orEmpty()
        return when {
            isEditable -> "input"
            isCheckable || cls.contains("switch") || cls.contains("checkbox") || cls.contains("toggle") || cls.contains("radiobutton") -> "switch"
            cls.contains("button") -> "btn"
            cls.contains("tab") -> "tab"
            node.isClickable || node.isLongClickable -> "item"
            node.isScrollable -> "scroll"
            else -> "text"
        }
    }

    private fun cleanText(raw: String?, maxLen: Int): String {
        if (raw.isNullOrBlank()) return ""
        val collapsed = raw.replace('\r', ' ').replace('\n', ' ').replace(Regex("\\s+"), " ").trim()
        return if (collapsed.length > maxLen) collapsed.take(maxLen - 1) + "…" else collapsed
    }

    private fun humanizeResId(resId: String): String {
        if (resId.isBlank()) return ""
        val cleaned = resId
            .removePrefix("btn_")
            .removePrefix("iv_")
            .removePrefix("tv_")
            .removePrefix("et_")
            .replace('_', ' ')
            .trim()
        // Ignore useless generic view IDs like "content", "container", "root", "frame"
        return if (cleaned.lowercase(Locale.US) in GENERIC_RES_IDS) "" else cleaned
    }

    private fun isInputMethodPackage(pkg: String): Boolean {
        val low = pkg.lowercase(Locale.US)
        return low.contains("inputmethod") || low.contains("honeyboard") || low.contains("gboard") || low.contains("keyboard")
    }

    private fun isPermissionOrDialogPackage(pkg: String): Boolean {
        val low = pkg.lowercase(Locale.US)
        return low.contains("permissioncontroller") || low.contains("packageinstaller")
    }

    companion object {
        private const val TAG = "FreefallA11y"
        private val GENERIC_RES_IDS = setOf(
            "content", "container", "root", "frame", "layout", "wrapper", "holder", "item", "list", "recycler"
        )
        private val instanceRef = AtomicReference<FreefallAccessibilityService?>(null)
        private val lastForegroundPackage = AtomicReference("")
        private val agentDispatchingGesture = AtomicBoolean(false)
        private val lastCrossAppActionMs = AtomicLong(0L)

        @Volatile
        private var lastNodeMap: Map<Int, AccessibilityNodeInfo> = emptyMap()

        @Volatile
        var onPhysicalTouchOverride: (() -> Unit)? = null

        private val _isConnected = MutableStateFlow(false)
        val isConnected: StateFlow<Boolean> = _isConnected.asStateFlow()

        private val _lastSnapshot = MutableStateFlow<AndroidUiSnapshot?>(null)
        val lastSnapshot: StateFlow<AndroidUiSnapshot?> = _lastSnapshot.asStateFlow()

        fun current(): FreefallAccessibilityService? = instanceRef.get()
    }
}
