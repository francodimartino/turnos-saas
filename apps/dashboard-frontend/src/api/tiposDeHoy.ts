/*
 * Formas de `GET /hoy` y de `/mensajes`, escritas a mano hasta que esas rutas estén en el contrato generado: ahí se
 * reemplazan por `Esquemas[...]`, sin tocar el resto del panel.
 */

export interface TramoDeOnda {
  start_at: string;
  end_at: string;
  ocupados: number;
  activos: number;
  nivel: "alta" | "baja" | null;
  hueco: boolean;
}

export interface Hueco {
  professional_id: string;
  professional_name: string;
  start_at: string;
  end_at: string;
  personas_en_espera: number;
}

interface Destinatario {
  end_customer_id: string;
  customer_name: string;
  enviado: boolean;
  enviado_at: string | null;
}

export interface TurnoSinConfirmar extends Destinatario {
  booking_id: string;
  service_name: string;
  professional_name: string;
  start_at: string;
}

export interface ClienteParaRecuperar extends Destinatario {
  ultima_visita: string;
  dias_desde_ultima: number;
  intervalo_dias: number;
}

export type TareaDeHoy =
  | { tipo: "aprobar"; cantidad: number; turnos_nuevos: number; cambios: number; vence_at: string }
  | { tipo: "hueco"; cantidad: number; destinatarios: Destinatario[] }
  | { tipo: "confirmar"; cantidad: number; destinatarios: TurnoSinConfirmar[] }
  | { tipo: "recuperar"; cantidad: number; destinatarios: ClienteParaRecuperar[] };

export interface ResumenDeHoy {
  dia: string;
  ahora: string;
  zona_horaria: string;
  cerrado: boolean;
  apertura: string | null;
  cierre: string | null;
  titular: {
    situacion: "sin_turnos" | "todo_lleno" | "todo_flojo" | "tranqui_a_full" | "a_full_a_tranqui" | "parejo";
    linea1: string;
    linea2: string;
    hora: string | null;
    turnos: number;
  };
  onda: TramoDeOnda[];
  hueco: Hueco | null;
  tareas: TareaDeHoy[];
}

export interface Borrador {
  tipo: "recordatorio" | "cambio" | "aviso_hueco" | "recuperacion";
  end_customer_id: string;
  customer_name: string | null;
  customer_phone: string;
  texto: string;
  enlace: string;
  whatsapp_url: string;
  booking_id: string | null;
  aviso_hueco_id: string | null;
  start_at: string | null;
}

export interface BorradoresDeHueco {
  borradores: Borrador[];
  sin_telefono: { end_customer_id: string; customer_name: string | null }[];
}

export type PedidoDeEnvio =
  | { tipo: "recordatorio"; booking_id: string }
  | { tipo: "aviso_hueco"; aviso_hueco_id: string }
  | { tipo: "recuperacion"; end_customer_id: string };

export interface EnvioConfirmado {
  id: string;
  tipo: string;
  end_customer_id: string;
  booking_id: string | null;
  aviso_hueco_id: string | null;
  confirmado_at: string;
}
