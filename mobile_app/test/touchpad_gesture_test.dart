import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:vpadconnect_mobile/screens/touchpad_view.dart';
import 'package:vpadconnect_mobile/services/pairing_service.dart';
import 'package:vpadconnect_mobile/services/remote_input_service.dart';

void main() {
  late RemoteInputService input;
  late List<Map<String, Object>> frames;
  late GlobalKey<State<TouchpadView>> viewKey;
  late dynamic gestureState;

  setUp(() {
    frames = [];
    viewKey = GlobalKey<State<TouchpadView>>();
    input = RemoteInputService(
      PairedSession(
        baseUri: Uri.parse('https://127.0.0.1:8765'),
        token: 'test-token',
        deviceName: 'Test phone',
        fingerprint:
            '0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef',
        gamepadAvailable: true,
      ),
      onStateFrame: frames.add,
    );
  });

  Future<void> mountSurface(WidgetTester tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: TouchpadView(key: viewKey, input: input),
        ),
      ),
    );
    await tester.pumpAndSettle();
    gestureState = viewKey.currentState as dynamic;
  }

  Map<String, int> mouse(Map<String, Object> frame) =>
      frame['mouse']! as Map<String, int>;

  int leftPressTransitions() {
    var previous = 0;
    var presses = 0;
    for (final frame in frames) {
      final left = mouse(frame)['left']!;
      if (previous == 0 && left == 1) presses++;
      previous = left;
    }
    return presses;
  }

  testWidgets('single tap emits one left click press and release', (
    tester,
  ) async {
    await mountSurface(tester);
    const location = Offset(100, 100);
    gestureState.dispatchTestPointerDown(1, location);
    await tester.pump(const Duration(milliseconds: 80));
    gestureState.dispatchTestPointerUp(1, location);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 560));

    expect(frames.where((frame) => mouse(frame)['left'] == 1), hasLength(1));
    expect(mouse(frames.last)['left'], 0);
    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('tap recognition delay controls single-click latency', (
    tester,
  ) async {
    await mountSurface(tester);
    gestureState.setTapRecognitionDelayForTesting(180);
    const location = Offset(100, 100);

    gestureState.dispatchTestPointerDown(1, location);
    gestureState.dispatchTestPointerUp(1, location);
    await tester.pump(const Duration(milliseconds: 179));
    expect(leftPressTransitions(), 0);

    await tester.pump(const Duration(milliseconds: 1));
    expect(leftPressTransitions(), 1);
    expect(mouse(frames.last)['left'], 1);

    await tester.pump(const Duration(milliseconds: 100));
    expect(mouse(frames.last)['left'], 0);

    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('tap recognition delay is adjustable in touchpad preferences', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(800, 1600);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    await mountSurface(tester);
    expect(find.text('Tap recognition delay'), findsOneWidget);
    expect(find.text('100 ms'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('double tap remains recognized inside configured delay', (
    tester,
  ) async {
    await mountSurface(tester);
    gestureState.setTapRecognitionDelayForTesting(220);
    const location = Offset(100, 100);

    gestureState.dispatchTestPointerDown(1, location);
    gestureState.dispatchTestPointerUp(1, location);
    await tester.pump(const Duration(milliseconds: 100));

    gestureState.dispatchTestPointerDown(2, location);
    gestureState.dispatchTestPointerUp(2, location);
    await tester.pump();
    expect(leftPressTransitions(), 1);

    await tester.pump(const Duration(milliseconds: 100));
    expect(leftPressTransitions(), 2);
    await tester.pump(const Duration(milliseconds: 100));
    expect(mouse(frames.last)['left'], 0);

    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('tap after configured delay becomes a separate click', (
    tester,
  ) async {
    await mountSurface(tester);
    gestureState.setTapRecognitionDelayForTesting(140);
    const location = Offset(100, 100);

    gestureState.dispatchTestPointerDown(1, location);
    gestureState.dispatchTestPointerUp(1, location);
    await tester.pump(const Duration(milliseconds: 141));
    expect(leftPressTransitions(), 1);

    gestureState.dispatchTestPointerDown(2, location);
    gestureState.dispatchTestPointerUp(2, location);
    await tester.pump(const Duration(milliseconds: 140));
    expect(leftPressTransitions(), 2);

    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('second tap does not click until it is released', (tester) async {
    await mountSurface(tester);
    gestureState.setTapRecognitionDelayForTesting(450);
    const location = Offset(100, 100);
    gestureState.dispatchTestPointerDown(1, location);
    gestureState.dispatchTestPointerUp(1, location);
    await tester.pump(const Duration(milliseconds: 110));
    final pressesBeforeSecondTap = frames
        .where((frame) => mouse(frame)['left'] == 1)
        .length;

    gestureState.dispatchTestPointerDown(2, location);
    await tester.pump(const Duration(milliseconds: 80));
    expect(
      frames.where((frame) => mouse(frame)['left'] == 1).length,
      pressesBeforeSecondTap,
    );
    gestureState.dispatchTestPointerUp(2, location);
    await tester.pump();
    expect(
      frames.where((frame) => mouse(frame)['left'] == 1).length,
      greaterThan(pressesBeforeSecondTap),
    );

    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('quick second release registers a second left click', (
    tester,
  ) async {
    await mountSurface(tester);
    gestureState.setTapRecognitionDelayForTesting(450);
    const location = Offset(100, 100);
    gestureState.dispatchTestPointerDown(1, location);
    gestureState.dispatchTestPointerUp(1, location);
    await tester.pump(const Duration(milliseconds: 40));
    gestureState.dispatchTestPointerDown(2, location);
    await tester.pump(const Duration(milliseconds: 70));
    gestureState.dispatchTestPointerUp(2, location);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 110));

    expect(leftPressTransitions(), 2);
    await tester.pump(const Duration(milliseconds: 110));
    expect(mouse(frames.last)['left'], 0);
    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('two-finger tap sends right click without left click', (
    tester,
  ) async {
    await mountSurface(tester);
    const location = Offset(100, 100);
    gestureState.dispatchTestPointerDown(1, location);
    await tester.pump(const Duration(milliseconds: 20));
    gestureState.dispatchTestPointerDown(2, location + const Offset(28, 0));
    await tester.pump(const Duration(milliseconds: 70));
    gestureState.dispatchTestPointerUp(1, location);
    gestureState.dispatchTestPointerUp(2, location + const Offset(28, 0));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 110));

    expect(frames.where((frame) => mouse(frame)['right'] == 1), hasLength(1));
    expect(frames.any((frame) => mouse(frame)['left'] == 1), isFalse);
    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('two-finger movement scrolls without pointer movement', (
    tester,
  ) async {
    await mountSurface(tester);
    const location = Offset(100, 100);
    gestureState.dispatchTestPointerDown(1, location);
    gestureState.dispatchTestPointerDown(2, location + const Offset(28, 0));
    await tester.pump(const Duration(milliseconds: 30));
    gestureState.dispatchTestPointerMove(1, location + const Offset(0, 30));
    gestureState.dispatchTestPointerMove(2, location + const Offset(28, 30));
    await tester.pump(const Duration(milliseconds: 20));

    expect(frames.any((frame) => mouse(frame)['scroll'] != 0), isTrue);
    expect(
      frames.any((frame) => mouse(frame)['dx'] != 0 || mouse(frame)['dy'] != 0),
      isFalse,
    );
    gestureState.dispatchTestPointerUp(1, location + const Offset(0, 30));
    gestureState.dispatchTestPointerUp(2, location + const Offset(28, 30));
    await tester.pump();
    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('double-tap hold starts a drag and cancellation releases it', (
    tester,
  ) async {
    await mountSurface(tester);
    gestureState.setTapRecognitionDelayForTesting(220);
    const location = Offset(100, 100);
    gestureState.dispatchTestPointerDown(1, location);
    await tester.pump(const Duration(milliseconds: 40));
    gestureState.dispatchTestPointerUp(1, location);
    await tester.pump(const Duration(milliseconds: 30));

    gestureState.dispatchTestPointerDown(2, location);
    await tester.pump(const Duration(milliseconds: 160));
    expect(mouse(frames.last)['left'], 1);
    gestureState.dispatchTestPointerMove(2, location + const Offset(12, 0));
    expect(mouse(frames.last)['left'], 1);
    await tester.pump(const Duration(milliseconds: 20));
    expect(frames.any((frame) => mouse(frame)['dx'] != 0), isTrue);
    gestureState.dispatchTestPointerCancel(2, location + const Offset(12, 0));
    await tester.pump();
    expect(mouse(frames.last)['left'], 0);

    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('held second tap does not produce a double click', (
    tester,
  ) async {
    await mountSurface(tester);
    const location = Offset(100, 100);
    gestureState.dispatchTestPointerDown(1, location);
    gestureState.dispatchTestPointerUp(1, location);
    await tester.pump(const Duration(milliseconds: 40));

    gestureState.dispatchTestPointerDown(2, location);
    await tester.pump(const Duration(milliseconds: 160));
    expect(leftPressTransitions(), 1);
    expect(mouse(frames.last)['left'], 1);

    gestureState.dispatchTestPointerUp(2, location);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 150));
    expect(leftPressTransitions(), 1);
    expect(mouse(frames.last)['left'], 0);

    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('moving second tap starts one drag without extra click', (
    tester,
  ) async {
    await mountSurface(tester);
    const location = Offset(100, 100);
    gestureState.dispatchTestPointerDown(1, location);
    gestureState.dispatchTestPointerUp(1, location);
    await tester.pump(const Duration(milliseconds: 30));
    final pressesAfterFirstTap = leftPressTransitions();
    gestureState.dispatchTestPointerDown(2, location);
    await tester.pump(const Duration(milliseconds: 40));
    gestureState.dispatchTestPointerMove(2, location + const Offset(12, 0));
    await tester.pump(const Duration(milliseconds: 20));
    expect(leftPressTransitions(), pressesAfterFirstTap + 1);
    expect(frames.any((frame) => mouse(frame)['dx'] != 0), isTrue);
    gestureState.dispatchTestPointerUp(2, location + const Offset(12, 0));
    await tester.pump(const Duration(milliseconds: 120));

    expect(leftPressTransitions(), 1);
    expect(mouse(frames.last)['left'], 0);
    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('touchpad captures drags so the parent page does not scroll', (
    tester,
  ) async {
    await mountSurface(tester);
    final scrollable = tester.state<ScrollableState>(
      find
          .ancestor(
            of: find.byKey(const ValueKey('touchpad-surface')),
            matching: find.byType(Scrollable),
          )
          .first,
    );
    final surface = tester.getRect(
      find.byKey(const ValueKey('touchpad-surface')),
    );
    final gesture = await tester.startGesture(surface.center);
    await gesture.moveBy(const Offset(0, -100));
    await tester.pump(const Duration(milliseconds: 50));

    expect(scrollable.position.pixels, 0);
    expect(frames.any((frame) => mouse(frame)['dy'] != 0), isTrue);

    await gesture.up();
    await tester.pumpAndSettle();
    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('focus mode enlarges the pad and keeps a clear exit control', (
    tester,
  ) async {
    await mountSurface(tester);
    final before = tester.getSize(
      find.byKey(const ValueKey('touchpad-surface')),
    );
    await tester.tap(find.byTooltip('Touchpad focus'));
    await tester.pumpAndSettle();
    final focused = tester.getSize(
      find.byKey(const ValueKey('touchpad-surface')),
    );

    expect(focused.height, greaterThan(before.height));
    expect(find.text('Touchpad preferences'), findsNothing);
    expect(find.text('Exit focus'), findsOneWidget);
    await tester.tap(find.byTooltip('Exit touchpad focus'));
    await tester.pumpAndSettle();
    expect(find.byTooltip('Touchpad focus'), findsOneWidget);

    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });
  testWidgets('single-finger movement keeps click edges immediate and batches motion', (
    tester,
  ) async {
    await mountSurface(tester);
    const start = Offset(100, 100);
    const end = Offset(112, 106);

    gestureState.dispatchTestPointerDown(21, start);
    final framesBeforeMove = frames.length;
    gestureState.dispatchTestPointerMove(21, end);

    // Starting a drag may emit an immediate mouse-button edge, but relative
    // movement itself must wait for the shared 8 ms input batch.
    expect(frames.length, greaterThan(framesBeforeMove));
    expect(mouse(frames.last)['left'], 1);
    expect(mouse(frames.last)['dx'], 0);

    final framesBeforeFlush = frames.length;
    await tester.pump(const Duration(milliseconds: 9));
    expect(frames.length, greaterThan(framesBeforeFlush));
    expect(mouse(frames.last)['dx'], 20);
    expect(mouse(frames.last)['dy'], 10);

    gestureState.dispatchTestPointerUp(21, end);
    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('two-finger scroll accumulates before the shared input flush', (
    tester,
  ) async {
    await mountSurface(tester);
    const first = Offset(100, 100);
    const second = Offset(128, 100);

    gestureState.dispatchTestPointerDown(22, first);
    gestureState.dispatchTestPointerDown(23, second);
    final framesBeforeScroll = frames.length;
    gestureState.dispatchTestPointerMove(22, first + const Offset(0, 12));

    expect(frames.length, framesBeforeScroll);
    await tester.pump(const Duration(milliseconds: 9));
    expect(frames.length, greaterThan(framesBeforeScroll));
    expect(mouse(frames.last)['scroll'], isNot(0));

    gestureState.dispatchTestPointerUp(22, first + const Offset(0, 12));
    gestureState.dispatchTestPointerUp(23, second);
    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

}
