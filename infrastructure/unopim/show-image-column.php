<?php
// Lets the product grid show the DAM image (mh_images) as a column: "usable in grid" is not exposed
// by the UnoPim REST API, so it is set through the attribute repository. Idempotent; no data deleted.
// Prints {"status": "enabled" | "unchanged" | "missing"}; "missing" means product visuals are not imported yet.
require '/var/www/html/vendor/autoload.php';
$app = require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$attribute = app(Webkul\Attribute\Repositories\AttributeRepository::class)->findOneByField('code', 'mh_images');
if (! $attribute) {
    echo json_encode(['status' => 'missing']);
    exit(0);
}
if ($attribute->usable_in_grid) {
    echo json_encode(['status' => 'unchanged']);
    exit(0);
}
$attribute->usable_in_grid = true;
$attribute->save();
echo json_encode(['status' => 'enabled']);
