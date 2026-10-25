<?php
// Isolated validation wiki only. These credentials never connect to production.
wfLoadExtension('Cargo');
wfLoadExtension('PageForms');
wfLoadExtension('TemplateData');
wfLoadExtension('ParserFunctions');
require_once __DIR__ . '/automation.php';
$wgShowExceptionDetails = true;
$wgShowDBErrorBacktrace = true;
$wgGroupPermissions['*']['edit'] = false;
$wgGroupPermissions['*']['createaccount'] = false;
$wgGroupPermissions['user']['edit'] = true;
