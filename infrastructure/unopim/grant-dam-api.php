<?php
// Adds the DAM REST permissions the catalogue integration needs (product images).
// Additive and idempotent: existing permissions are kept, nothing is deleted.
require '/var/www/html/vendor/autoload.php';
$app = require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$name = 'Market Hardware catalogue integration';
$repo = app(Webkul\AdminApi\Repositories\ApiKeyRepository::class);
$key = $repo->findOneByField('name', $name);
if (! $key) {
    fwrite(STDERR, "Integration not provisioned yet; run scripts/configure-catalog.py first.\n");
    exit(1);
}
$required = [
    'api.dam', 'api.dam.assets', 'api.dam.assets.upload', 'api.dam.assets.re-upload',
    'api.dam.assets.download', 'api.dam.assets.getById', 'api.dam.assets.metadata',
    'api.dam.directory', 'api.dam.directory.create', 'api.dam.directory.getById',
    'api.dam.tags', 'api.dam.tags.all', 'api.dam.tags.create', 'api.dam.tags.bulk-assign',
    'api.dam.linked-resource', 'api.dam.linked-resource.get',
];
$current = (array) $key->permissions;
$missing = array_values(array_diff($required, $current));
if ($missing) {
    $repo->update(['permissions' => array_values(array_merge($current, $missing))], $key->id);
}
echo json_encode(['added' => count($missing)]);
