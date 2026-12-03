import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:vpadconnect_mobile/screens/gamepad_view.dart';
import 'package:vpadconnect_mobile/services/pairing_service.dart';
import 'package:vpadconnect_mobile/services/remote_input_service.dart';

void main() {
  for (final size in const [Size(844, 390), Size(720, 280)]) {
    testWidgets('gamepad fits landscape viewport ${size.width}x${size.height}', (
      tester,
    ) async {
      tester.view.physicalSize = size;
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final input = RemoteInputService(
        PairedSession(
          baseUri: Uri.parse('https://127.0.0.1:8765'),
          token: 'test-token',
          deviceName: 'Test phone',
          fingerprint:
              '0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef',
          gamepadAvailable: true,
        ),
      );

      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: GamepadView(input: input, gamepadAvailable: true),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Standard'), findsOneWidget);
      expect(find.text('LEFT STICK'), findsOneWidget);
      expect(find.text('RIGHT STICK'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
      await input.dispose();
    });
  }

  testWidgets('joystick drag does not scroll the gamepad page', (tester) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final frames = <Map<String, Object>>[];
    final input = RemoteInputService(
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

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: GamepadView(input: input, gamepadAvailable: true)),
      ),
    );
    await tester.pumpAndSettle();
    final stick = find.byKey(const ValueKey('left-stick-stick-capture'));
    final scrollable = tester.state<ScrollableState>(
      find.byType(Scrollable).first,
    );
    final gesture = await tester.startGesture(tester.getRect(stick).center);
    await gesture.moveBy(const Offset(0, -45));
    await tester.pump(const Duration(milliseconds: 30));

    expect(scrollable.position.pixels, 0);
    expect(
      (frames.last['joystick']! as Map<String, int>)['left_y'],
      isNot(128),
    );
    await gesture.up();
    await tester.pumpAndSettle();
    await tester.pumpWidget(const SizedBox.shrink());
    await input.dispose();
  });

  testWidgets('unchanged gamepad states do not generate redundant frames', (
    tester,
  ) async {
    final frames = <Map<String, Object>>[];
    final input = RemoteInputService(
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
    addTearDown(input.dispose);

    input.setStick('left', .35, -.2);
    await tester.pump(const Duration(milliseconds: 9));
    expect(frames, hasLength(1));

    // Repeated samples that quantize to the same XInput bytes are ignored.
    input.setStick('left', .35, -.2);
    await tester.pump(const Duration(milliseconds: 20));
    expect(frames, hasLength(1));

    input.setStick('left', .5, -.2);
    await tester.pump(const Duration(milliseconds: 9));
    expect(frames, hasLength(2));

    // Digital edges stay immediate, while duplicate states are not resent.
    input.setButton('A', true);
    expect(frames, hasLength(3));
    input.setButton('A', true);
    expect(frames, hasLength(3));
    input.setButton('A', false);
    expect(frames, hasLength(4));
  });
  testWidgets('analog trigger still streams values and releases cleanly', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final frames = <Map<String, Object>>[];
    final input = RemoteInputService(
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
    addTearDown(input.dispose);

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: GamepadView(input: input, gamepadAvailable: true)),
      ),
    );
    await tester.pumpAndSettle();

    final trigger = find.text('L2');
    expect(trigger, findsOneWidget);
    final gesture = await tester.startGesture(tester.getRect(trigger).center);
    await gesture.moveBy(const Offset(48, 0));
    await tester.pump(const Duration(milliseconds: 20));

    expect(frames, isNotEmpty);
    expect(
      (frames.last['analog']! as Map<String, int>)['L2'],
      greaterThan(0),
    );

    await gesture.up();
    await tester.pump(const Duration(milliseconds: 20));
    expect((frames.last['analog']! as Map<String, int>)['L2'], 0);

    await tester.pumpWidget(const SizedBox.shrink());
  });

}
