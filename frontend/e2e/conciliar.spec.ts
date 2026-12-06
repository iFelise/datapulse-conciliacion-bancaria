import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const BANK = "Fecha;Descripción;Valor\n03/11/2026;PAGO FV-1001;500.000\n04/11/2026;ABONO FV-1002;97.500\n05/11/2026;OTRO;80.000\n06/11/2026;CUOTA;-9.000\n";
const SALES = "Fecha;Factura;Cliente;Total\n02/11/2026;FV-1001;Ana Peña;500.000\n04/11/2026;FV-1002;Luis Mora;100.000\n";

const csv = (name: string, text: string) => ({ name, mimeType: "text/csv", buffer: Buffer.from(text) });

async function upload(page: Page, bank = BANK, sales = SALES) {
  await page.getByLabel("Archivo de banco").setInputFiles(csv("banco.csv", bank));
  await page.getByLabel("Archivo de ventas").setInputFiles(csv("ventas.csv", sales));
  await expect(page.getByText("Qué columna es cada cosa")).toHaveCount(2);
}

async function check(page: Page, name: string) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), name).toBe(false);
  expect((await new AxeBuilder({ page }).analyze()).violations, name).toEqual([]);
  const folder = process.env.SHOTS;
  if (folder) await page.screenshot({ path: `${folder}/${test.info().project.name}-${name}.png` });
}

const filter = (page: Page, name: string) => page.getByRole("group", { name: "Mostrar" }).getByRole("button", { name });

test("el ejemplo se concilia, se revisa y se descarga", async ({ page }) => {
  await page.goto("/");
  await check(page, "1-inicio");
  await page.getByRole("button", { name: "Probar con un ejemplo" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Quedan 5 cruces por revisar");
  await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
  await check(page, "2-resultado");

  await filter(page, "Por revisar").click();
  await check(page, "3-revisar");
  await page.getByRole("button", { name: "Sí cuadra" }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Quedan 4 cruces por revisar");
  // El foco pasa a la siguiente duda.
  await expect(page.getByRole("button", { name: "Sí cuadra" }).first()).toBeFocused();
  await page.getByRole("status").getByRole("button", { name: "Deshacer" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Quedan 5 cruces por revisar");
  for (let left = 5; left > 0; left--) await page.getByRole("button", { name: left % 2 ? "Sí cuadra" : "No cuadra" }).first().click();
  await expect(page.getByText("No queda nada por revisar")).toBeVisible();

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Descargar Excel" }).click();
  expect((await download).suggestedFilename()).toBe("conciliacion-2026-11.xlsx");

  await filter(page, "Falta en el banco").click();
  await check(page, "4-faltantes");
  await page.getByText("fuera del cruce").click();
  await expect(page.getByText("NOMINA QUINCENA").first()).toBeVisible();
  await check(page, "5-fuera");
});

test("archivos propios: columnas, cruce, explicación y búsqueda", async ({ page }) => {
  await page.goto("/");
  await upload(page);
  await check(page, "6-columnas");
  await page.getByRole("button", { name: "Conciliar" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Queda 1 cruce por revisar");
  await expect(page.getByText("faltan $ 2.500 (2,5 %)")).toBeVisible();
  await page.getByRole("button", { name: "Conciliado. Ver por qué" }).click();
  await expect(page.getByText("Misma referencia, mismo valor, 1 día de diferencia.")).toBeVisible();
  await page.getByRole("button", { name: "Separar" }).click();
  await expect(page.getByText("Separado a mano.")).toHaveCount(2);
  await page.getByRole("searchbox").fill("ana pena");
  await expect(page.locator(".row")).toHaveCount(1);
  await page.getByRole("searchbox").fill("zzz");
  await expect(page.getByText("Nada coincide con «zzz».")).toBeVisible();

  // Volver conserva los archivos y las decisiones si nada cambia.
  await page.getByRole("button", { name: "Cambiar archivos" }).click();
  await expect(page.getByText("banco.csv")).toBeVisible();
  await page.getByRole("button", { name: "Conciliar" }).click();
  await expect(page.getByText("Separado a mano.")).toHaveCount(2);
});

test("las cifras grandes caben en su columna", async ({ page }) => {
  await page.goto("/");
  await upload(page, BANK.replace("500.000", "91.234.567.890,55"), SALES.replace("500.000", "91.234.567.890,55"));
  await page.getByRole("button", { name: "Conciliar" }).click();
  await expect(page.locator(".row").first()).toBeVisible();
  const spilled = await page.locator(".value, .total").evaluateAll((all) => all.filter((e) => e.scrollWidth > e.clientWidth + 1).length);
  expect(spilled).toBe(0);
  await check(page, "7-cifras");
});

test("los errores dicen qué corregir", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Conciliar" }).click();
  await expect(page.getByText("Faltan archivos")).toBeVisible();
  await page.getByLabel("Archivo de banco").setInputFiles(csv("extracto.pdf", "%PDF-1.7"));
  await expect(page.getByText("Es un PDF.")).toBeVisible();
  await upload(page);
  await expect(page.getByText("Es un PDF.")).toBeHidden();

  await page.getByLabel("Margen entre la venta y el pago").fill("90");
  await page.getByRole("button", { name: "Conciliar" }).click();
  await expect(page.getByText("El margen va de 0 a 60 días.")).toBeVisible();
  await page.getByLabel("Margen entre la venta y el pago").fill("3");
  await page.getByRole("button", { name: "Las entradas y salidas vienen separadas" }).click();
  await page.getByRole("button", { name: "Conciliar" }).click();
  await expect(page.getByText("Elige las columnas de fecha y valor en banco.")).toBeVisible();
  await page.getByRole("combobox", { name: "Entradas" }).selectOption("Valor");
  await page.getByRole("button", { name: "Conciliar" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Queda 1 cruce por revisar");

  await page.route("**/api/report", (route) => route.abort());
  await page.getByRole("button", { name: "Descargar Excel" }).click();
  await expect(page.getByText("No se pudo enviar el archivo.")).toBeVisible();
});

test("el extracto con una columna de débito o crédito separa las salidas", async ({ page }) => {
  await page.goto("/");
  await upload(page, "Fecha;Descripción;Tipo;Valor\n03/11/2026;PAGO FV-1001;C;500.000\n04/11/2026;NOMINA;D;900.000\n");
  await expect(page.getByLabel("Débito o crédito")).toHaveValue("2");
  await check(page, "7-tipo");
  await page.getByRole("button", { name: "Conciliar" }).click();
  await page.getByText("fuera del cruce").click();
  await expect(page.getByText("Salida de dinero.")).toBeVisible();
});

test("el Excel sale de lo que se ve, aunque el margen cambie mientras se concilia", async ({ page }) => {
  await page.goto("/");
  await upload(page);
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/reconcile", async (route) => {
    await held;
    await route.continue();
  });
  await page.getByRole("button", { name: "Conciliar" }).click();
  await page.getByLabel("Margen entre la venta y el pago").fill("45");
  release();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Queda 1 cruce por revisar");
  const report = page.waitForRequest("**/api/report");
  await page.getByRole("button", { name: "Descargar Excel" }).click();
  expect((await report).postDataBuffer()!.toString()).toContain('"tolerance_days":3');
});

test("una respuesta que no son datos se explica en español", async ({ page }) => {
  await page.goto("/");
  await upload(page);
  await page.route("**/api/reconcile", (route) => route.fulfill({ contentType: "text/html", body: "<h1>Error</h1>" }));
  await page.getByRole("button", { name: "Conciliar" }).click();
  await expect(page.getByText("La respuesta del servidor llegó incompleta")).toBeVisible();
});

test("fechas sin año y valores ambiguos se aclaran en la pantalla", async ({ page }) => {
  await page.goto("/");
  await upload(page, "Fecha;Descripción;Valor\n03/11;PAGO FV-1001;500.000\n04/11;OTRO;80.250\n", SALES);
  await page.getByRole("button", { name: "Conciliar" }).click();
  await expect(page.getByText("Las fechas de banco no tienen año.")).toBeVisible();
  await page.getByLabel("Año del último movimiento").fill("2026");
  await expect(page.getByText("Las fechas de banco no tienen año.")).toBeHidden();
  const bank = page.getByRole("region", { name: "Banco", exact: true });
  await expect(bank.getByText("500.000 se lee en miles.")).toBeVisible();
  await bank.getByRole("button", { name: "Son decimales" }).click();
  await expect(bank.getByText("500.000 se lee con tres decimales.")).toBeVisible();
  await bank.getByRole("button", { name: "Son miles" }).click();
  await check(page, "8-dudas");
  await page.getByRole("button", { name: "Conciliar" }).click();
  await expect(page.getByRole("button", { name: "Conciliado. Ver por qué" })).toHaveCount(1);
});

test("lee un Excel antiguo", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Archivo de banco").setInputFiles("../backend/tests/extracto.xls");
  await expect(page.getByText("2 filas con datos")).toBeVisible();
});
