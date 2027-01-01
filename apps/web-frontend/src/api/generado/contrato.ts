/**
 * Generado desde contratos/ con openapi-typescript (npm run api:generar). No editar a mano.
 */

export interface paths {
    "/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Health
         * @description 200 solo si el servicio responde y Postgres contesta; 503 sin detalles internos en cualquier otro caso.
         */
        get: operations["health_health_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ver Negocio */
        get: operations["ver_negocio_negocios__slug__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/aviso-hueco": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Ver Aviso Hueco */
        post: operations["ver_aviso_hueco_negocios__slug__aviso_hueco_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/aviso-hueco/confirmar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Tomar Hueco */
        post: operations["tomar_hueco_negocios__slug__aviso_hueco_confirmar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/codigos": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Pedir Codigo */
        post: operations["pedir_codigo_negocios__slug__codigos_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/enlace-turno": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Ver Enlace */
        post: operations["ver_enlace_negocios__slug__enlace_turno_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/enlace-turno/cancelar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancelar Por Enlace */
        post: operations["cancelar_por_enlace_negocios__slug__enlace_turno_cancelar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/enlace-turno/confirmar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Confirmar Asistencia */
        post: operations["confirmar_asistencia_negocios__slug__enlace_turno_confirmar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/enlace-turno/horarios": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Horarios Por Enlace */
        post: operations["horarios_por_enlace_negocios__slug__enlace_turno_horarios_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/enlace-turno/mover": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Mover Por Enlace */
        post: operations["mover_por_enlace_negocios__slug__enlace_turno_mover_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/huecos": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ver Huecos */
        get: operations["ver_huecos_negocios__slug__huecos_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/lista-espera": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ver Lista Espera */
        get: operations["ver_lista_espera_negocios__slug__lista_espera_get"];
        put?: never;
        /** Anotarse */
        post: operations["anotarse_negocios__slug__lista_espera_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/lista-espera/{pedido_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Borrar Pedido */
        delete: operations["borrar_pedido_negocios__slug__lista_espera__pedido_id__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/mis-datos": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ver Mis Datos */
        get: operations["ver_mis_datos_negocios__slug__mis_datos_get"];
        put?: never;
        post?: never;
        /** Borrar Mis Datos */
        delete: operations["borrar_mis_datos_negocios__slug__mis_datos_delete"];
        options?: never;
        head?: never;
        /** Editar Mis Datos */
        patch: operations["editar_mis_datos_negocios__slug__mis_datos_patch"];
        trace?: never;
    };
    "/negocios/{slug}/mis-datos/email": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Confirmar Cambio De Email */
        post: operations["confirmar_cambio_de_email_negocios__slug__mis_datos_email_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/mis-datos/email/codigos": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Pedir Codigo De Cambio De Email */
        post: operations["pedir_codigo_de_cambio_de_email_negocios__slug__mis_datos_email_codigos_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/mis-turnos": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ver Mis Turnos */
        get: operations["ver_mis_turnos_negocios__slug__mis_turnos_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/reportes": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Denunciar Negocio */
        post: operations["denunciar_negocio_negocios__slug__reportes_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/reservas": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reservar */
        post: operations["reservar_negocios__slug__reservas_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/reservas/{reserva_id}/cancelar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancelar Turno */
        post: operations["cancelar_turno_negocios__slug__reservas__reserva_id__cancelar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/reservas/{reserva_id}/huecos": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Horarios Para Mover */
        get: operations["horarios_para_mover_negocios__slug__reservas__reserva_id__huecos_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/reservas/{reserva_id}/mover": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Mover Turno */
        post: operations["mover_turno_negocios__slug__reservas__reserva_id__mover_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/sesion": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ver Sesion */
        get: operations["ver_sesion_negocios__slug__sesion_get"];
        put?: never;
        /** Iniciar Sesion */
        post: operations["iniciar_sesion_negocios__slug__sesion_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/sesion/cerrar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cerrar Sesion */
        post: operations["cerrar_sesion_negocios__slug__sesion_cerrar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/negocios/{slug}/sesion/reautenticar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reautenticar */
        post: operations["reautenticar_negocios__slug__sesion_reautenticar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /** AlternativaOut */
        AlternativaOut: {
            /**
             * Fin
             * Format: date-time
             */
            fin: string;
            /**
             * Inicio
             * Format: date-time
             */
            inicio: string;
            /** Profesional */
            profesional: string;
            /**
             * Profesional Id
             * Format: uuid
             */
            profesional_id: string;
        };
        /** AvisoHuecoIn */
        AvisoHuecoIn: {
            /** Token */
            token: string;
        };
        /** CanalOut */
        CanalOut: {
            /** Canal */
            canal: string;
            /** Identificador */
            identificador: string;
            /** Verificado */
            verificado: boolean;
        };
        /** CancelacionOut */
        CancelacionOut: {
            /** Codigo */
            codigo: string;
            /** Estado */
            estado: string;
            /**
             * Fin
             * Format: date-time
             */
            fin: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Inicio
             * Format: date-time
             */
            inicio: string;
        };
        /** CodigoPedidoOut */
        CodigoPedidoOut: {
            /** Estado */
            estado: string;
            /** Vigencia Minutos */
            vigencia_minutos: number;
        };
        /** ConfirmarCambioEmailIn */
        ConfirmarCambioEmailIn: {
            /** Codigo */
            codigo: string;
            /** Email */
            email: string;
        };
        /** DenunciaIn */
        DenunciaIn: {
            /**
             * Motivo
             * @enum {string}
             */
            motivo: "suplantacion" | "contenido_inapropiado" | "fraude" | "spam" | "otro";
            /**
             * Texto
             * @default
             */
            texto: string;
            /** Turnstile Token */
            turnstile_token?: string | null;
        };
        /** DenunciaOut */
        DenunciaOut: {
            /**
             * Estado
             * @constant
             */
            estado: "recibida";
        };
        /** DetalleErrorOut */
        DetalleErrorOut: {
            /** Codigo */
            codigo: string;
            /** Mensaje */
            mensaje: string;
        };
        /** DetalleFueraDePlazoEnlaceOut */
        DetalleFueraDePlazoEnlaceOut: {
            /**
             * Codigo
             * @constant
             */
            codigo: "fuera_de_plazo";
            /** Contacto */
            contacto: string | null;
            /** Horas Plazo */
            horas_plazo: number;
            /** Mensaje */
            mensaje: string;
        };
        /** DetalleFueraDePlazoOut */
        DetalleFueraDePlazoOut: {
            /**
             * Codigo
             * @constant
             */
            codigo: "fuera_de_plazo";
            /** Horas Plazo */
            horas_plazo: number;
            /** Mensaje */
            mensaje: string;
        };
        /** DetalleHorarioOcupadoOut */
        DetalleHorarioOcupadoOut: {
            /** Alternativas */
            alternativas: components["schemas"]["AlternativaOut"][];
            /**
             * Codigo
             * @constant
             */
            codigo: "horario_ocupado";
            /** De Otros Profesionales */
            de_otros_profesionales: boolean;
            /** Mensaje */
            mensaje: string;
        };
        /** DetalleParametrosOut */
        DetalleParametrosOut: {
            /** Campos */
            campos: string[];
            /**
             * Codigo
             * @constant
             */
            codigo: "parametros_invalidos";
            /** Mensaje */
            mensaje: string;
        };
        /** DetalleRedirigidoOut */
        DetalleRedirigidoOut: {
            /**
             * Codigo
             * @constant
             */
            codigo: "slug_redirigido";
            /** Mensaje */
            mensaje: string;
            /** Slug Vigente */
            slug_vigente: string;
        };
        /** EditarDatosIn */
        EditarDatosIn: {
            /**
             * Nombre
             * @default null
             */
            nombre: string | null;
            /**
             * Telefono
             * @default null
             */
            telefono: string | null;
        };
        /** EnlaceTurnoIn */
        EnlaceTurnoIn: {
            /** Token */
            token: string;
        };
        /** EnlaceTurnoOut */
        EnlaceTurnoOut: {
            /** Atendia Antes */
            atendia_antes: string | null;
            /** Cambio Vence En */
            cambio_vence_en: string | null;
            /** Codigo */
            codigo: string;
            /** Confirmado */
            confirmado: boolean;
            /** Contacto */
            contacto: string | null;
            /** En Plazo */
            en_plazo: boolean;
            /** Estado */
            estado: string;
            /**
             * Fin
             * Format: date-time
             */
            fin: string;
            /** Fin Propuesto */
            fin_propuesto: string | null;
            /** Horas Plazo */
            horas_plazo: number;
            /**
             * Inicio
             * Format: date-time
             */
            inicio: string;
            /** Inicio Propuesto */
            inicio_propuesto: string | null;
            /** Negocio */
            negocio: string;
            /** Profesional */
            profesional: string;
            /** Profesional Atiende */
            profesional_atiende: boolean;
            /** Servicio */
            servicio: string;
        };
        /** ErrorFueraDePlazoEnlaceOut */
        ErrorFueraDePlazoEnlaceOut: {
            detail: components["schemas"]["DetalleFueraDePlazoEnlaceOut"];
        };
        /** ErrorFueraDePlazoOut */
        ErrorFueraDePlazoOut: {
            detail: components["schemas"]["DetalleFueraDePlazoOut"];
        };
        /** ErrorHorarioOcupadoOut */
        ErrorHorarioOcupadoOut: {
            detail: components["schemas"]["DetalleHorarioOcupadoOut"];
        };
        /** ErrorOut */
        ErrorOut: {
            detail: components["schemas"]["DetalleErrorOut"];
        };
        /** ErrorParametrosOut */
        ErrorParametrosOut: {
            detail: components["schemas"]["DetalleParametrosOut"];
        };
        /** ErrorRedirigidoOut */
        ErrorRedirigidoOut: {
            detail: components["schemas"]["DetalleRedirigidoOut"];
        };
        /** HorariosDelEnlaceIn */
        HorariosDelEnlaceIn: {
            /** Desde */
            desde: string;
            /** Hasta */
            hasta: string;
            /** Token */
            token: string;
        };
        /** HuecoOfrecidoOut */
        HuecoOfrecidoOut: {
            /**
             * Fin
             * Format: date-time
             */
            fin: string;
            /**
             * Inicio
             * Format: date-time
             */
            inicio: string;
            /** Negocio */
            negocio: string;
            /** Profesional */
            profesional: string;
            /** Servicio */
            servicio: string;
        };
        /** HuecoOut */
        HuecoOut: {
            /**
             * Fin
             * Format: date-time
             */
            fin: string;
            /**
             * Inicio
             * Format: date-time
             */
            inicio: string;
        };
        /** HuecosMoverOut */
        HuecosMoverOut: {
            /** Huecos */
            huecos: components["schemas"]["HuecoOut"][];
            /** Limite Alcanzado */
            limite_alcanzado: boolean;
            /** Ultima Fecha */
            ultima_fecha: string;
            /** Zona Horaria */
            zona_horaria: string;
        };
        /** HuecosNegocioOut */
        HuecosNegocioOut: {
            /** Huecos */
            huecos: components["schemas"]["HuecoOut"][];
            /** Limite Alcanzado */
            limite_alcanzado: boolean;
            /** Ultima Fecha */
            ultima_fecha: string;
            /** Zona Horaria */
            zona_horaria: string;
        };
        /** IniciarSesionIn */
        IniciarSesionIn: {
            /** Codigo */
            codigo: string;
            /** Email */
            email: string;
        };
        /** MisDatosOut */
        MisDatosOut: {
            /** Canales */
            canales: components["schemas"]["CanalOut"][];
            /** Email */
            email: string | null;
            /** Lista Espera */
            lista_espera: components["schemas"]["PedidoEsperaOut"][];
            /** Nombre */
            nombre: string | null;
            politica: components["schemas"]["PoliticaOut"] | null;
            /** Telefono */
            telefono: string | null;
        };
        /** MisTurnosOut */
        MisTurnosOut: {
            /** Cancelados */
            cancelados: components["schemas"]["TurnoCanceladoOut"][];
            /** Turnos */
            turnos: components["schemas"]["TurnoPropioOut"][];
        };
        /** MoverDelEnlaceIn */
        MoverDelEnlaceIn: {
            /** Inicio */
            inicio: string;
            /** Token */
            token: string;
        };
        /** MovimientoIn */
        MovimientoIn: {
            /** Inicio */
            inicio: string;
        };
        /** MovimientoOut */
        MovimientoOut: {
            /** Cambio Vence En */
            cambio_vence_en: string | null;
            /** Codigo */
            codigo: string;
            /**
             * Fin
             * Format: date-time
             */
            fin: string;
            /** Fin Propuesto */
            fin_propuesto: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Inicio
             * Format: date-time
             */
            inicio: string;
            /** Inicio Propuesto */
            inicio_propuesto: string | null;
            /** Resultado */
            resultado: string;
        };
        /** NegocioOut */
        NegocioOut: {
            /** Color Principal */
            color_principal: string | null;
            /** Color Secundario */
            color_secundario: string | null;
            /** Direccion */
            direccion: string | null;
            /** Logo */
            logo: string | null;
            /** Nombre */
            nombre: string;
            /** Profesionales */
            profesionales: components["schemas"]["ProfesionalOut"][];
            /** Servicios */
            servicios: components["schemas"]["ServicioOut"][];
            /** Slug */
            slug: string;
            /** Zona Horaria */
            zona_horaria: string;
        };
        /** PedidoEsperaIn */
        PedidoEsperaIn: {
            /**
             * Acepta Politica
             * @default false
             */
            acepta_politica: boolean;
            /** Dia */
            dia: string;
            /**
             * Franja
             * @enum {string}
             */
            franja: "manana" | "tarde" | "cualquiera";
            /**
             * Nombre
             * @default null
             */
            nombre: string | null;
            /**
             * Profesional Id
             * @default null
             */
            profesional_id: string | null;
            /** Servicio Id */
            servicio_id: string;
            /**
             * Telefono
             * @default null
             */
            telefono: string | null;
            /**
             * Version Politica
             * @default null
             */
            version_politica: string | null;
        };
        /** PedidoEsperaOut */
        PedidoEsperaOut: {
            /**
             * Dia
             * Format: date
             */
            dia: string;
            /**
             * Estado
             * @enum {string}
             */
            estado: "activo" | "cumplido" | "cancelado";
            /**
             * Franja
             * @enum {string}
             */
            franja: "manana" | "tarde" | "cualquiera";
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Profesional */
            profesional: string | null;
            /** Profesional Id */
            profesional_id: string | null;
            /** Servicio */
            servicio: string;
            /**
             * Servicio Id
             * Format: uuid
             */
            servicio_id: string;
        };
        /** PedidosEsperaOut */
        PedidosEsperaOut: {
            /** Pedidos */
            pedidos: components["schemas"]["PedidoEsperaOut"][];
        };
        /** PedirCambioEmailIn */
        PedirCambioEmailIn: {
            /** Email */
            email: string;
            /**
             * Turnstile Token
             * @default null
             */
            turnstile_token: string | null;
        };
        /** PedirCodigoIn */
        PedirCodigoIn: {
            /** Email */
            email: string;
            /** Turnstile Token */
            turnstile_token?: string | null;
        };
        /** PoliticaOut */
        PoliticaOut: {
            /**
             * Aceptada At
             * Format: date-time
             */
            aceptada_at: string;
            /** Version */
            version: string;
        };
        /** ProfesionalOut */
        ProfesionalOut: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Nombre */
            nombre: string;
            /** Servicios */
            servicios: string[];
        };
        /** ReautenticadaOut */
        ReautenticadaOut: {
            /** Estado */
            estado: string;
            /** Vigencia Minutos */
            vigencia_minutos: number;
        };
        /** ReautenticarIn */
        ReautenticarIn: {
            /** Codigo */
            codigo: string;
            /** Email */
            email: string;
        };
        /** ReservaIn */
        ReservaIn: {
            /**
             * Acepta Politica
             * @default false
             */
            acepta_politica: boolean;
            /** Inicio */
            inicio: string;
            /**
             * Nombre
             * @default null
             */
            nombre: string | null;
            /**
             * Profesional Id
             * @default null
             */
            profesional_id: string | null;
            /** Servicio Id */
            servicio_id: string;
            /**
             * Telefono
             * @default null
             */
            telefono: string | null;
            /**
             * Version Politica
             * @default null
             */
            version_politica: string | null;
        };
        /** ReservaOut */
        ReservaOut: {
            /** Estado */
            estado: string;
            /**
             * Fin
             * Format: date-time
             */
            fin: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Inicio
             * Format: date-time
             */
            inicio: string;
            /** Profesional */
            profesional: string;
            /** Servicio */
            servicio: string;
            /** Vence En */
            vence_en: string | null;
        };
        /** SaludOut */
        SaludOut: {
            /** Commit */
            commit: string;
            /** Estado */
            estado: string;
        };
        /** ServicioOut */
        ServicioOut: {
            /**
             * Articulo
             * @enum {string}
             */
            articulo: "un" | "una" | "unos" | "unas";
            /** Duracion Minutos */
            duracion_minutos: number;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Nombre */
            nombre: string;
            /** Precio */
            precio: number;
            /** Profesionales */
            profesionales: string[];
        };
        /** SesionActualOut */
        SesionActualOut: {
            /** Autenticada */
            autenticada: boolean;
            /** Email Enmascarado */
            email_enmascarado: string | null;
            /** Expira En Seg */
            expira_en_seg: number;
        };
        /** SesionCerradaOut */
        SesionCerradaOut: {
            /** Estado */
            estado: string;
        };
        /** SesionIniciadaOut */
        SesionIniciadaOut: {
            /** Estado */
            estado: string;
            /** Expira En Seg */
            expira_en_seg: number;
        };
        /** TomarHuecoIn */
        TomarHuecoIn: {
            /**
             * Acepta Politica
             * @default false
             */
            acepta_politica: boolean;
            /**
             * Nombre
             * @default null
             */
            nombre: string | null;
            /**
             * Telefono
             * @default null
             */
            telefono: string | null;
            /** Token */
            token: string;
            /**
             * Version Politica
             * @default null
             */
            version_politica: string | null;
        };
        /** TurnoCanceladoOut */
        TurnoCanceladoOut: {
            /**
             * Desenlace
             * @enum {string}
             */
            desenlace: "rechazado" | "vencido" | "cancelado";
            /**
             * Fin
             * Format: date-time
             */
            fin: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Inicio
             * Format: date-time
             */
            inicio: string;
            /** Motivo */
            motivo: string | null;
            /** Profesional */
            profesional: string;
            /** Servicio */
            servicio: string;
        };
        /** TurnoPropioOut */
        TurnoPropioOut: {
            /** Atendia Antes */
            atendia_antes: string | null;
            /** Cambio Vence En */
            cambio_vence_en: string | null;
            /** Codigo */
            codigo: string;
            /** Estado */
            estado: string;
            /**
             * Fin
             * Format: date-time
             */
            fin: string;
            /** Fin Propuesto */
            fin_propuesto: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Inicio
             * Format: date-time
             */
            inicio: string;
            /** Inicio Propuesto */
            inicio_propuesto: string | null;
            /** Profesional */
            profesional: string;
            /** Profesional Atiende */
            profesional_atiende: boolean;
            /** Resultado Cambio */
            resultado_cambio: ("aprobado" | "rechazado" | "vencido") | null;
            /** Servicio */
            servicio: string;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    health_health_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SaludOut"];
                };
            };
            /** @description Service Unavailable */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SaludOut"];
                };
            };
        };
    };
    ver_negocio_negocios__slug__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NegocioOut"];
                };
            };
            /** @description El negocio cambió su dirección: el cuerpo trae la vigente. */
            301: {
                headers: {
                    /** @description El mismo pedido hecho a la dirección vigente. */
                    Location?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorRedirigidoOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    ver_aviso_hueco_negocios__slug__aviso_hueco_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AvisoHuecoIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HuecoOfrecidoOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    tomar_hueco_negocios__slug__aviso_hueco_confirmar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TomarHuecoIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReservaOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El pedido choca con el estado actual (horario ocupado, turno que ya no se puede cambiar, fuera de plazo...). */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorHorarioOcupadoOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    pedir_codigo_negocios__slug__codigos_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PedirCodigoIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CodigoPedidoOut"];
                };
            };
            /** @description El captcha no es válido. */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    ver_enlace_negocios__slug__enlace_turno_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EnlaceTurnoIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EnlaceTurnoOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    cancelar_por_enlace_negocios__slug__enlace_turno_cancelar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EnlaceTurnoIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CancelacionOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El pedido choca con el estado actual (horario ocupado, turno que ya no se puede cambiar, fuera de plazo...). */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorFueraDePlazoEnlaceOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    confirmar_asistencia_negocios__slug__enlace_turno_confirmar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EnlaceTurnoIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EnlaceTurnoOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El pedido choca con el estado actual (horario ocupado, turno que ya no se puede cambiar, fuera de plazo...). */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    horarios_por_enlace_negocios__slug__enlace_turno_horarios_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["HorariosDelEnlaceIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HuecosMoverOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El pedido choca con el estado actual (horario ocupado, turno que ya no se puede cambiar, fuera de plazo...). */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorFueraDePlazoEnlaceOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    mover_por_enlace_negocios__slug__enlace_turno_mover_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MoverDelEnlaceIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MovimientoOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El pedido choca con el estado actual (horario ocupado, turno que ya no se puede cambiar, fuera de plazo...). */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorHorarioOcupadoOut"] | components["schemas"]["ErrorFueraDePlazoEnlaceOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    ver_huecos_negocios__slug__huecos_get: {
        parameters: {
            query: {
                servicio_id: string;
                desde: string;
                hasta: string;
                profesional_id?: string | null;
            };
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HuecosNegocioOut"];
                };
            };
            /** @description El negocio cambió su dirección: el cuerpo trae la vigente. */
            301: {
                headers: {
                    /** @description El mismo pedido hecho a la dirección vigente. */
                    Location?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorRedirigidoOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    ver_lista_espera_negocios__slug__lista_espera_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PedidosEsperaOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    anotarse_negocios__slug__lista_espera_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PedidoEsperaIn"];
            };
        };
        responses: {
            /** @description Ese pedido ya estaba anotado: no se duplica. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PedidoEsperaOut"];
                };
            };
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PedidoEsperaOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El pedido choca con el estado actual (horario ocupado, turno que ya no se puede cambiar, fuera de plazo...). */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    borrar_pedido_negocios__slug__lista_espera__pedido_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
                pedido_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    ver_mis_datos_negocios__slug__mis_datos_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MisDatosOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    borrar_mis_datos_negocios__slug__mis_datos_delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    editar_mis_datos_negocios__slug__mis_datos_patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EditarDatosIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MisDatosOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    confirmar_cambio_de_email_negocios__slug__mis_datos_email_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ConfirmarCambioEmailIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    /** @description La cookie de sesión de este negocio (`HttpOnly`): el token nunca viaja en el cuerpo. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MisDatosOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El pedido choca con el estado actual (horario ocupado, turno que ya no se puede cambiar, fuera de plazo...). */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    pedir_codigo_de_cambio_de_email_negocios__slug__mis_datos_email_codigos_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PedirCambioEmailIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CodigoPedidoOut"];
                };
            };
            /** @description El captcha no es válido. */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    ver_mis_turnos_negocios__slug__mis_turnos_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MisTurnosOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    denunciar_negocio_negocios__slug__reportes_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DenunciaIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DenunciaOut"];
                };
            };
            /** @description El captcha no es válido. */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    reservar_negocios__slug__reservas_post: {
        parameters: {
            query?: never;
            header?: {
                /** @description Identifica un intento de reserva (un UUID que genera quien reserva). Repetir el mismo pedido con la misma clave devuelve el mismo turno sin crear otro; la misma clave con otro pedido es 409 `clave_reutilizada`. Las claves se conservan 24 horas. */
                "Idempotency-Key"?: string;
            };
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReservaIn"];
            };
        };
        responses: {
            /** @description El turno quedó creado, o ya lo estaba (clave repetida: el mismo turno y `Idempotent-Replayed`). */
            201: {
                headers: {
                    /** @description `true` si es el turno que ya había creado un pedido anterior con la misma clave. */
                    "Idempotent-Replayed"?: "true";
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReservaOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El pedido choca con el estado actual (horario ocupado, turno que ya no se puede cambiar, fuera de plazo...). */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorHorarioOcupadoOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    cancelar_turno_negocios__slug__reservas__reserva_id__cancelar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
                reserva_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CancelacionOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El pedido choca con el estado actual (horario ocupado, turno que ya no se puede cambiar, fuera de plazo...). */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorFueraDePlazoOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    horarios_para_mover_negocios__slug__reservas__reserva_id__huecos_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
                reserva_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HuecosMoverOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El pedido choca con el estado actual (horario ocupado, turno que ya no se puede cambiar, fuera de plazo...). */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorFueraDePlazoOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    mover_turno_negocios__slug__reservas__reserva_id__mover_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
                reserva_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MovimientoIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MovimientoOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El pedido choca con el estado actual (horario ocupado, turno que ya no se puede cambiar, fuera de plazo...). */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorFueraDePlazoOut"] | components["schemas"]["ErrorHorarioOcupadoOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    ver_sesion_negocios__slug__sesion_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SesionActualOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    iniciar_sesion_negocios__slug__sesion_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["IniciarSesionIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    /** @description La cookie de sesión de este negocio (`HttpOnly`): el token nunca viaja en el cuerpo. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SesionIniciadaOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    cerrar_sesion_negocios__slug__sesion_cerrar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SesionCerradaOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    reautenticar_negocios__slug__sesion_reautenticar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReautenticarIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReautenticadaOut"];
                };
            };
            /** @description No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve. */
            401: {
                headers: {
                    /** @description Borra la cookie de sesión de este negocio. */
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El origen del pedido no es el de la web, o hace falta verificar un código reciente. */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El negocio, el turno o el recurso pedido no existe o no es de esta persona. */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`). */
            408: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El cuerpo supera el tope, o la ruta no admite cuerpo. */
            413: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description La dirección del pedido supera el largo permitido. */
            414: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"] | components["schemas"]["ErrorParametrosOut"];
                };
            };
            /** @description Demasiados pedidos o intentos: esperar lo que indica `Retry-After`. */
            429: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description Error interno, sin detalles. */
            500: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
            /** @description El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos. */
            503: {
                headers: {
                    /** @description Segundos que hay que esperar antes de reintentar. */
                    "Retry-After"?: number;
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
}
