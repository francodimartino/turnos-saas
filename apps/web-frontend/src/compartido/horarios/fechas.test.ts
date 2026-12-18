import { afterEach, describe, expect, it } from "vitest";
import { describirInstante, diaCorto, fechaEnZona, fechaLarga, horaEnZona, instanteDe, mesCorto, msHastaMedianoche, numeroDeDia, sumarDias, zonaValida } from "./fechas";

const BA = "America/Argentina/Buenos_Aires";
const ZONA_ORIGINAL = process.env["TZ"];

afterEach(() => {
  if (ZONA_ORIGINAL === undefined) delete process.env["TZ"];
  else process.env["TZ"] = ZONA_ORIGINAL;
});

describe("fecha y hora en la zona del negocio", () => {
  it("las 22:30 del 17 en Buenos Aires siguen siendo el 17 aunque en UTC ya sea el 18", () => {
    const instante = new Date("2026-12-18T01:30:00Z");
    expect(fechaEnZona(instante, BA)).toBe("2026-12-17");
    expect(horaEnZona(instante, BA)).toBe("22:30");
  });

  it.each(["Asia/Tokyo", "Pacific/Auckland", "America/Los_Angeles", "UTC"])(
    "con el navegador en %s se ve lo mismo que en Buenos Aires",
    (zonaDelNavegador) => {
      process.env["TZ"] = zonaDelNavegador;
      const instante = new Date("2026-12-18T01:30:00Z");
      if (zonaDelNavegador === "Asia/Tokyo") expect(instante.getHours()).toBe(10); // el navegador sí está en otra zona
      expect(fechaEnZona(instante, BA)).toBe("2026-12-17");
      expect(horaEnZona(instante, BA)).toBe("22:30");
      expect(fechaLarga(fechaEnZona(instante, BA))).toBe("jueves 17 de diciembre");
    },
  );

  it("medianoche es 00:00 y no 24:00", () => {
    expect(horaEnZona(new Date("2026-12-17T03:00:00Z"), BA)).toBe("00:00");
    expect(fechaEnZona(new Date("2026-12-17T03:00:00Z"), BA)).toBe("2026-12-17");
    expect(fechaEnZona(new Date("2026-12-17T02:59:59Z"), BA)).toBe("2026-12-16");
  });

  it("un horario con desfase de la zona y el mismo en UTC son el mismo día y hora", () => {
    expect(horaEnZona(instanteDe("2026-12-18T10:00:00-03:00")!, BA)).toBe("10:00");
    expect(horaEnZona(instanteDe("2026-12-18T13:00:00Z")!, BA)).toBe("10:00");
  });

  it("instanteDe rechaza lo que no es una fecha", () => {
    expect(instanteDe("mañana")).toBeNull();
    expect(instanteDe("")).toBeNull();
  });

  it("una zona desconocida cae a la de Argentina", () => {
    expect(zonaValida("Marte/Olympus")).toBe(BA);
    expect(zonaValida("America/Argentina/Cordoba")).toBe("America/Argentina/Cordoba");
  });
});

describe("describirInstante", () => {
  it("escribe el día y la hora del negocio, no los del navegador", () => {
    process.env["TZ"] = "Asia/Tokyo";
    expect(describirInstante(new Date("2026-12-18T01:30:00Z"), BA)).toBe("jueves 17 de diciembre, 22:30 hs");
  });
});

describe("calendario", () => {
  it("suma días cruzando fin de mes y de año, y el 29 de febrero", () => {
    expect(sumarDias("2026-12-17", 30)).toBe("2027-01-16");
    expect(sumarDias("2026-12-31", 1)).toBe("2027-01-01");
    expect(sumarDias("2028-02-28", 1)).toBe("2028-02-29");
    expect(sumarDias("2026-12-17", 0)).toBe("2026-12-17");
  });

  it("abrevia día, número y mes en español", () => {
    expect(diaCorto("2026-12-17")).toBe("jue");
    expect(numeroDeDia("2026-12-07")).toBe("7");
    expect(mesCorto("2026-12-17")).toBe("dic");
    expect(fechaLarga("2026-12-18")).toBe("viernes 18 de diciembre");
  });
});

describe("msHastaMedianoche", () => {
  it("cuenta hasta la medianoche del negocio, no la del navegador", () => {
    process.env["TZ"] = "Asia/Tokyo";
    // 23:59:30 en Buenos Aires = 02:59:30 UTC del día siguiente
    expect(msHastaMedianoche(new Date("2026-12-18T02:59:30Z"), BA)).toBe(30_000);
    expect(msHastaMedianoche(new Date("2026-12-18T03:00:00Z"), BA)).toBe(24 * 3_600_000);
  });

  it("descuenta los milisegundos ya transcurridos", () => {
    expect(msHastaMedianoche(new Date("2026-12-18T02:59:30.250Z"), BA)).toBe(29_750);
  });
});
