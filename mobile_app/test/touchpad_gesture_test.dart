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

  testWidgets('single tap emits one left click press and release', (
    tester,
  ) async {
    await mountSurface(tester);
    const location = Offset(100, 100);
    gestureState.dispatchTestPointerDown(1, location);
    await tester.pump(const Duration(milliseconds: 80));
    gestureState.dispatchTestPointerUp(1, location);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 110));

    expect(frames.where((frame) => mouse(frame)['left'] == 1), hasLength(1));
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
    const location = Offset(100, 100);
    gestureState.dispatchTestPointerDown(1, location);
    await tester.pump(const Duration(milliseconds: 40));
    gestureState.dispatchTestPointerUp(1, location);
    await tester.pump(const Duration(milliseconds: 30));

    gestureState.dispatchTestPointerDown(2, location);
    await tester.pump(const Duration(milliseconds: 160));
    expect(mouse(frames.last)['left'], 1);
    gestureState.dispatchTestPointerMove(2, location + const Offset(12, 0));
    await tester.pump(const Duration(milliseconds: 20));
    expect(frames.any((frame) => mouse(frame)['dx'] != 0), isTrue);
    gestureState.dispatchTestPointerCancel(2, location + const Offset(12, 0));
    await tester.pump();
    expect(mouse(frames.last)['left'], 0);

    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });
}
