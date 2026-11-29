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
}
