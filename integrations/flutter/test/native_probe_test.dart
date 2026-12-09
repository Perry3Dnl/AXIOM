import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:exonoms_flutter_probe/main.dart';

void main() {
  testWidgets('Real Flutter button executes native EXONOMS calculation',
      (tester) async {
    final path = Platform.environment['EXONOMS_PROBE'];
    expect(path, isNotNull, reason: 'CI must build the native executable first');
    expect(File(path!).existsSync(), isTrue);
    await tester.pumpWidget(ProbeApp(executable: path));
    expect(find.text('Ready'), findsOneWidget);
    await tester.runAsync(() async {
      await tester.tap(find.byKey(const Key('calculate')));
      final deadline = DateTime.now().add(const Duration(seconds: 12));
      while (DateTime.now().isBefore(deadline)) {
        await Future<void>.delayed(const Duration(milliseconds: 50));
        await tester.pump();
        if (find.text('42').evaluate().isNotEmpty) break;
      }
    });
    await tester.pumpAndSettle();
    expect(find.text('42'), findsOneWidget);
    expect(tester.widget<ElevatedButton>(find.byKey(const Key('calculate'))).onPressed,
        isNotNull);
  });

  test('Native launch failure is surfaced, not replaced by a Dart calculation',
      () async {
    final directory = Directory.systemTemp.createTempSync('exonoms-missing-');
    try {
      await expectLater(calculate('${directory.path}/absent'), throwsA(isA<ProcessException>()));
    } finally {
      directory.deleteSync();
    }
  });
}
