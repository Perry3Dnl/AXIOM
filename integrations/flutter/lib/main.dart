import 'dart:io';
import 'package:flutter/material.dart';

Future<String> calculate(String executable) async {
  final result = await Process.run(executable, const <String>[])
      .timeout(const Duration(seconds: 10));
  if (result.exitCode != 0) {
    throw StateError('Native calculation failed: ${result.exitCode}');
  }
  final output = (result.stdout as String).trim();
  if (!RegExp(r'^-?[0-9]+$').hasMatch(output)) {
    throw const FormatException('Expected an exact integer');
  }
  return output;
}

void main() {
  final path = Platform.environment['EXONOMS_PROBE'];
  if (path == null || path.isEmpty) {
    throw StateError('Set EXONOMS_PROBE to the native executable path');
  }
  runApp(ProbeApp(executable: path));
}

class ProbeApp extends StatefulWidget {
  const ProbeApp({super.key, required this.executable});
  final String executable;
  @override
  State<ProbeApp> createState() => _ProbeAppState();
}

class _ProbeAppState extends State<ProbeApp> {
  String display = 'Ready';
  bool busy = false;

  Future<void> runCalculation() async {
    setState(() { busy = true; display = 'Calculating'; });
    try {
      final result = await calculate(widget.executable);
      if (mounted) setState(() { display = result; });
    } catch (_) {
      if (mounted) setState(() { display = 'Calculation failed'; });
    } finally {
      if (mounted) setState(() { busy = false; });
    }
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
    home: Scaffold(
      appBar: AppBar(title: const Text('EXONOMS + Flutter')),
      body: Center(child: Column(mainAxisSize: MainAxisSize.min, children: [
        Text(display, key: const Key('result')),
        ElevatedButton(
          key: const Key('calculate'),
          onPressed: busy ? null : runCalculation,
          child: const Text('Calculate'),
        ),
      ])),
    ),
  );
}
