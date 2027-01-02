/**
 * Generado desde contratos/ con openapi-typescript (npm run api:generar). No editar a mano.
 */

export interface paths {
    "/agenda": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ver Agenda */
        get: operations["ver_agenda_agenda_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/cuenta": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Cuenta
         * @description De quién es la sesión, tenga o no un negocio: el panel no repite un pedido sin saberlo.
         */
        get: operations["cuenta_auth_cuenta_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/invitacion/aceptar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Aceptar Invitacion */
        post: operations["aceptar_invitacion_auth_invitacion_aceptar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/invitaciones": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Invitaciones De La Cuenta */
        get: operations["invitaciones_de_la_cuenta_auth_invitaciones_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/invitaciones/{tenant_user_id}/aceptar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Aceptar Invitacion Pendiente */
        post: operations["aceptar_invitacion_pendiente_auth_invitaciones__tenant_user_id__aceptar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/login": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Login */
        post: operations["login_auth_login_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/logout": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Logout */
        post: operations["logout_auth_logout_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/mfa/enrolar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Enrolar Mfa */
        post: operations["enrolar_mfa_auth_mfa_enrolar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/mfa/verificar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Verificar Mfa */
        post: operations["verificar_mfa_auth_mfa_verificar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/negocios": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Negocios De La Cuenta */
        get: operations["negocios_de_la_cuenta_auth_negocios_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/negocios/{tenant_id}/entrar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Entrar Al Negocio */
        post: operations["entrar_al_negocio_auth_negocios__tenant_id__entrar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/recuperar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Pedir Recuperacion */
        post: operations["pedir_recuperacion_auth_recuperar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/recuperar/confirmar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Fijar Contrasena */
        post: operations["fijar_contrasena_auth_recuperar_confirmar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/refrescar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Refrescar */
        post: operations["refrescar_auth_refrescar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/sesion": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Sesion */
        get: operations["sesion_auth_sesion_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/bloqueos-disponibilidad": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar Bloqueos */
        get: operations["listar_bloqueos_bloqueos_disponibilidad_get"];
        put?: never;
        /** Crear Bloqueo */
        post: operations["crear_bloqueo_bloqueos_disponibilidad_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/bloqueos-disponibilidad/{bloqueo_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ver Bloqueo */
        get: operations["ver_bloqueo_bloqueos_disponibilidad__bloqueo_id__get"];
        put?: never;
        post?: never;
        /** Borrar Bloqueo */
        delete: operations["borrar_bloqueo_bloqueos_disponibilidad__bloqueo_id__delete"];
        options?: never;
        head?: never;
        /** Modificar Bloqueo */
        patch: operations["modificar_bloqueo_bloqueos_disponibilidad__bloqueo_id__patch"];
        trace?: never;
    };
    "/calendar/callback": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Callback */
        get: operations["callback_calendar_callback_get"];
        put?: never;
        /** Callback Json */
        post: operations["callback_json_calendar_callback_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/clientes": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar */
        get: operations["listar_clientes_get"];
        put?: never;
        /** Alta */
        post: operations["alta_clientes_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/clientes/{cliente_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Detalle */
        get: operations["detalle_clientes__cliente_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Editar */
        patch: operations["editar_clientes__cliente_id__patch"];
        trace?: never;
    };
    "/clientes/{cliente_id}/anonimizar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Anonimizar */
        post: operations["anonimizar_clientes__cliente_id__anonimizar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/clientes/{cliente_id}/telefono/confirmar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Confirmar Telefono */
        post: operations["confirmar_telefono_clientes__cliente_id__telefono_confirmar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/clientes/{cliente_id}/unir": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Anticipar Union */
        get: operations["anticipar_union_clientes__cliente_id__unir_get"];
        put?: never;
        /** Unir */
        post: operations["unir_clientes__cliente_id__unir_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/cuenta/contrasena": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cambiar Contrasena */
        post: operations["cambiar_contrasena_cuenta_contrasena_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/cuenta/email": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Solicitar Cambio Email */
        post: operations["solicitar_cambio_email_cuenta_email_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/cuenta/email/confirmar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Confirmar Cambio Email */
        post: operations["confirmar_cambio_email_cuenta_email_confirmar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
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
    "/hoy": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ver Hoy */
        get: operations["ver_hoy_hoy_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/lista-espera": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar */
        get: operations["listar_lista_espera_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/lista-espera/{pedido_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Dar De Baja */
        delete: operations["dar_de_baja_lista_espera__pedido_id__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/local/apariencia": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Modificar Apariencia */
        patch: operations["modificar_apariencia_local_apariencia_patch"];
        trace?: never;
    };
    "/local/avisos": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Leer Avisos */
        get: operations["leer_avisos_local_avisos_get"];
        /** Cambiar Avisos */
        put: operations["cambiar_avisos_local_avisos_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/local/logo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Subir Logo */
        post: operations["subir_logo_local_logo_post"];
        /** Borrar Logo */
        delete: operations["borrar_logo_local_logo_delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/local/settings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Leer Settings */
        get: operations["leer_settings_local_settings_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Modificar Settings */
        patch: operations["modificar_settings_local_settings_patch"];
        trace?: never;
    };
    "/mensajes/borradores/cambio": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Borrador Cambio */
        post: operations["borrador_cambio_mensajes_borradores_cambio_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/mensajes/borradores/hueco": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Borradores Hueco */
        post: operations["borradores_hueco_mensajes_borradores_hueco_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/mensajes/borradores/recordatorio": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Borrador Recordatorio */
        post: operations["borrador_recordatorio_mensajes_borradores_recordatorio_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/mensajes/borradores/recuperacion": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Borrador Recuperacion */
        post: operations["borrador_recuperacion_mensajes_borradores_recuperacion_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/mensajes/envios": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Confirmar Envio */
        post: operations["confirmar_envio_mensajes_envios_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/packs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar Los Packs */
        get: operations["listar_los_packs_packs_get"];
        put?: never;
        /** Asignar Pack */
        post: operations["asignar_pack_packs_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/profesionales": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar Los Profesionales */
        get: operations["listar_los_profesionales_profesionales_get"];
        put?: never;
        /** Crear Profesional */
        post: operations["crear_profesional_profesionales_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/profesionales/{profesional_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ver Profesional */
        get: operations["ver_profesional_profesionales__profesional_id__get"];
        put?: never;
        post?: never;
        /** Borrar Profesional */
        delete: operations["borrar_profesional_profesionales__profesional_id__delete"];
        options?: never;
        head?: never;
        /** Modificar Profesional */
        patch: operations["modificar_profesional_profesionales__profesional_id__patch"];
        trace?: never;
    };
    "/profesionales/{profesional_id}/servicios": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Servicios Del Profesional */
        get: operations["servicios_del_profesional_profesionales__profesional_id__servicios_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/profesionales/{profesional_id}/servicios/{servicio_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Asignar Servicio */
        put: operations["asignar_servicio_profesionales__profesional_id__servicios__servicio_id__put"];
        post?: never;
        /** Quitar Servicio */
        delete: operations["quitar_servicio_profesionales__profesional_id__servicios__servicio_id__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/profesionales/{profesional_id}/turnos-futuros": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Turnos Futuros */
        get: operations["turnos_futuros_profesionales__profesional_id__turnos_futuros_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/profesionales/{profesional_id}/turnos-futuros/pasar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Pasar */
        post: operations["pasar_profesionales__profesional_id__turnos_futuros_pasar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/profesionales/{professional_id}/calendar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Estado */
        get: operations["estado_profesionales__professional_id__calendar_get"];
        put?: never;
        post?: never;
        /** Desconectar */
        delete: operations["desconectar_profesionales__professional_id__calendar_delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/profesionales/{professional_id}/calendar/conexion": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Iniciar */
        post: operations["iniciar_profesionales__professional_id__calendar_conexion_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/reglas-disponibilidad": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar Reglas */
        get: operations["listar_reglas_reglas_disponibilidad_get"];
        put?: never;
        /** Crear Regla */
        post: operations["crear_regla_reglas_disponibilidad_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/reglas-disponibilidad/{regla_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ver Regla */
        get: operations["ver_regla_reglas_disponibilidad__regla_id__get"];
        put?: never;
        post?: never;
        /** Borrar Regla */
        delete: operations["borrar_regla_reglas_disponibilidad__regla_id__delete"];
        options?: never;
        head?: never;
        /** Modificar Regla */
        patch: operations["modificar_regla_reglas_disponibilidad__regla_id__patch"];
        trace?: never;
    };
    "/servicios": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar Los Servicios */
        get: operations["listar_los_servicios_servicios_get"];
        put?: never;
        /** Crear Servicio */
        post: operations["crear_servicio_servicios_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/servicios/{servicio_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ver Servicio */
        get: operations["ver_servicio_servicios__servicio_id__get"];
        put?: never;
        post?: never;
        /** Borrar Servicio */
        delete: operations["borrar_servicio_servicios__servicio_id__delete"];
        options?: never;
        head?: never;
        /** Modificar Servicio */
        patch: operations["modificar_servicio_servicios__servicio_id__patch"];
        trace?: never;
    };
    "/staff": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar */
        get: operations["listar_staff_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/staff/invitaciones": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Invitar */
        post: operations["invitar_staff_invitaciones_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/staff/{staff_id}/desactivar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Desactivar */
        post: operations["desactivar_staff__staff_id__desactivar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/staff/{staff_id}/owner": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Cambiar Owner */
        put: operations["cambiar_owner_staff__staff_id__owner_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/staff/{staff_id}/permisos": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Cambiar Permisos */
        put: operations["cambiar_permisos_staff__staff_id__permisos_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/staff/{staff_id}/reactivar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reactivar */
        post: operations["reactivar_staff__staff_id__reactivar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/turnos": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar */
        get: operations["listar_turnos_get"];
        put?: never;
        /** Crear */
        post: operations["crear_turnos_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/turnos/cancelar-por-email": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancelar Por Email */
        post: operations["cancelar_por_email_turnos_cancelar_por_email_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/turnos/{turno_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Detalle */
        get: operations["detalle_turnos__turno_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/turnos/{turno_id}/aprobar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Aprobar */
        post: operations["aprobar_turnos__turno_id__aprobar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/turnos/{turno_id}/cambio/aprobar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Aprobar Cambio */
        post: operations["aprobar_cambio_turnos__turno_id__cambio_aprobar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/turnos/{turno_id}/cambio/rechazar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Rechazar Cambio */
        post: operations["rechazar_cambio_turnos__turno_id__cambio_rechazar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/turnos/{turno_id}/cancelar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancelar */
        post: operations["cancelar_turnos__turno_id__cancelar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/turnos/{turno_id}/completar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Completar */
        post: operations["completar_turnos__turno_id__completar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/turnos/{turno_id}/enlace/anular": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Anular Enlace */
        post: operations["anular_enlace_turnos__turno_id__enlace_anular_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/turnos/{turno_id}/mover": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Mover */
        post: operations["mover_turnos__turno_id__mover_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/turnos/{turno_id}/rechazar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Rechazar */
        post: operations["rechazar_turnos__turno_id__rechazar_post"];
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
        /** AceptarInvitacionIn */
        AceptarInvitacionIn: {
            /** Password */
            password: string;
            /** Token Hash */
            token_hash: string;
            /** Turnstile Token */
            turnstile_token?: string | null;
        };
        /** AgendaOut */
        AgendaOut: {
            /** Apertura */
            apertura: string | null;
            /** Cierre */
            cierre: string | null;
            /**
             * Dia
             * Format: date
             */
            dia: string;
            /** Profesionales */
            profesionales: components["schemas"]["ProfesionalEnAgendaOut"][];
            /** Sin Horarios */
            sin_horarios: boolean;
            /** Zona Horaria */
            zona_horaria: string;
        };
        /** AltaCliente */
        AltaCliente: {
            /** Email */
            email?: string | null;
            /** Extra Data */
            extra_data?: {
                [key: string]: unknown;
            };
            /** Name */
            name: string;
            /** Phone */
            phone: string;
        };
        /** AltaPack */
        AltaPack: {
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /** Expires At */
            expires_at?: string | null;
            /**
             * Service Id
             * Format: uuid
             */
            service_id: string;
            /** Total Sessions */
            total_sessions: number;
        };
        /** AltaTurno */
        AltaTurno: {
            /** Booking Pack Id */
            booking_pack_id?: string | null;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /**
             * Professional Id
             * Format: uuid
             */
            professional_id: string;
            /**
             * Service Id
             * Format: uuid
             */
            service_id: string;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
        };
        /** AnonimizacionOut */
        AnonimizacionOut: {
            calendario: components["schemas"]["CalendarioLimpiezaOut"];
            /** Id */
            id: string;
            /** Sin Cliente Identificable */
            sin_cliente_identificable: boolean;
        };
        /** AparienciaParche */
        AparienciaParche: {
            /** Cancelacion Plazo Horas */
            cancelacion_plazo_horas?: unknown;
            /** Color Principal */
            color_principal?: unknown;
            /** Color Secundario */
            color_secundario?: unknown;
        };
        /** Asignacion */
        Asignacion: {
            /**
             * Profesional Id
             * Format: uuid
             */
            profesional_id: string;
            /**
             * Turno Id
             * Format: uuid
             */
            turno_id: string;
        };
        /** AsignacionOut */
        AsignacionOut: {
            /** Confirmation Mode */
            confirmation_mode: string;
            /**
             * Professional Id
             * Format: uuid
             */
            professional_id: string;
            /**
             * Service Id
             * Format: uuid
             */
            service_id: string;
        };
        /** AvisosCuerpo */
        AvisosCuerpo: {
            /** Cambios */
            cambios: components["schemas"]["CambioAvisosCuerpo"][];
        };
        /** AvisosOut */
        AvisosOut: {
            /** Canales */
            canales: components["schemas"]["CanalOut"][];
            /** Staff */
            staff: components["schemas"]["DestinatarioOut"][];
        };
        /** BajaStaff */
        BajaStaff: {
            /**
             * Deja De Atender
             * @default false
             */
            deja_de_atender: boolean;
        };
        /** BloqueoIn */
        BloqueoIn: {
            /**
             * End At
             * Format: date-time
             */
            end_at: string;
            /** Professional Id */
            professional_id?: string | null;
            /** Reason */
            reason?: string | null;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
        };
        /** BloqueoOut */
        BloqueoOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * End At
             * Format: date-time
             */
            end_at: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Professional Id */
            professional_id: string | null;
            /** Reason */
            reason: string | null;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
        };
        /** BloqueoParche */
        BloqueoParche: {
            /** End At */
            end_at?: string | null;
            /** Reason */
            reason?: string | null;
            /** Start At */
            start_at?: string | null;
        };
        /** BorradorDeHueco */
        BorradorDeHueco: {
            /**
             * End At
             * Format: date-time
             */
            end_at: string;
            /**
             * Professional Id
             * Format: uuid
             */
            professional_id: string;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
        };
        /** BorradorDeRecuperacion */
        BorradorDeRecuperacion: {
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
        };
        /** BorradorDeTurno */
        BorradorDeTurno: {
            /**
             * Booking Id
             * Format: uuid
             */
            booking_id: string;
        };
        /** BorradorOut */
        BorradorOut: {
            /** Aviso Hueco Id */
            aviso_hueco_id: string | null;
            /** Booking Id */
            booking_id: string | null;
            /** Customer Name */
            customer_name: string | null;
            /** Customer Phone */
            customer_phone: string;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /** Enlace */
            enlace: string;
            /** Start At */
            start_at: string | null;
            /** Texto */
            texto: string;
            /**
             * Tipo
             * @enum {string}
             */
            tipo: "recordatorio" | "cambio" | "aviso_hueco" | "recuperacion";
            /** Whatsapp Url */
            whatsapp_url: string;
        };
        /** BorradoresDeHuecoOut */
        BorradoresDeHuecoOut: {
            /** Borradores */
            borradores: components["schemas"]["BorradorOut"][];
            /** Restantes */
            restantes: number;
            /** Sin Telefono */
            sin_telefono: components["schemas"]["SinTelefonoOut"][];
        };
        /** CalendarioLimpiezaOut */
        CalendarioLimpiezaOut: {
            /** Estado */
            estado: string;
            /** Eventos */
            eventos: number | null;
            /** No Limpiados */
            no_limpiados: number | null;
        };
        /** CalendarioOut */
        CalendarioOut: {
            /** Estado */
            estado: string;
        };
        /** CambiarContrasenaIn */
        CambiarContrasenaIn: {
            /** Contrasena Actual */
            contrasena_actual: string;
            /** Contrasena Nueva */
            contrasena_nueva: string;
        };
        /** CambiarContrasenaOut */
        CambiarContrasenaOut: {
            /** Otras Sesiones Cerradas */
            otras_sesiones_cerradas: boolean;
        };
        /** CambioAvisosCuerpo */
        CambioAvisosCuerpo: {
            /** Canal Email */
            canal_email?: boolean | null;
            /**
             * Canal Whatsapp
             * @default false
             */
            canal_whatsapp: boolean;
            /**
             * Por Defecto
             * @default false
             */
            por_defecto: boolean;
            /** Recibe Avisos */
            recibe_avisos?: boolean | null;
            /**
             * Staff Id
             * Format: uuid
             */
            staff_id: string;
        };
        /** CampoExtraOut */
        CampoExtraOut: {
            /** Key */
            key: string;
            /** Label */
            label?: string | null;
        } & {
            [key: string]: unknown;
        };
        /** CanalClienteOut */
        CanalClienteOut: {
            /** Canal */
            canal: string;
            /** Verificado */
            verificado: boolean;
        };
        /** CanalOut */
        CanalOut: {
            /** Canal */
            canal: string;
            /** Disponible */
            disponible: boolean;
        };
        /** CancelacionEnBloque */
        CancelacionEnBloque: {
            /** Cantidad Esperada */
            cantidad_esperada?: number | null;
            /**
             * Confirmar
             * @default false
             */
            confirmar: boolean;
            /** Email */
            email: string;
            /** Motivo */
            motivo?: string | null;
        };
        /** CancelacionEnBloqueOut */
        CancelacionEnBloqueOut: {
            /** Canceladas */
            canceladas: number;
            /** Cantidad */
            cantidad: number;
            /** Confirmada */
            confirmada: boolean;
            /** Omitidas */
            omitidas: number;
            /** Restantes */
            restantes: number;
            /** Tope */
            tope: number;
            /** Turnos */
            turnos: components["schemas"]["TurnoCanceladoEnBloqueOut"][];
        };
        /** ClienteFichaOut */
        ClienteFichaOut: {
            /** Canales */
            canales: components["schemas"]["CanalClienteOut"][];
            /** Channel */
            channel: string | null;
            /** Created At */
            created_at: string | null;
            /** Deleted At */
            deleted_at: string | null;
            /** Email */
            email: string | null;
            /** Extra Data */
            extra_data: {
                [key: string]: unknown;
            } | null;
            /** Id */
            id: string;
            /** Intervalo Dias */
            intervalo_dias: number | null;
            /** Name */
            name: string | null;
            /** Notas */
            notas: string | null;
            /** Para Recuperar */
            para_recuperar: boolean;
            /** Phone */
            phone: string | null;
            /** Proximo Turno */
            proximo_turno: string | null;
            /** Sin Cliente Identificable */
            sin_cliente_identificable: boolean;
            /** Telefono Sin Comprobar */
            telefono_sin_comprobar: boolean;
            /** Ultima Visita */
            ultima_visita: string | null;
            /** Visitas */
            visitas: number;
        };
        /** ClienteListadoOut */
        ClienteListadoOut: {
            /** Canales */
            canales: components["schemas"]["CanalClienteOut"][];
            /** Channel */
            channel: string | null;
            /** Created At */
            created_at: string | null;
            /** Deleted At */
            deleted_at: string | null;
            /** Email */
            email: string | null;
            /** Id */
            id: string;
            /** Name */
            name: string | null;
            /** Para Recuperar */
            para_recuperar: boolean;
            /** Phone */
            phone: string | null;
            /** Proximo Turno */
            proximo_turno: string | null;
            /** Sin Cliente Identificable */
            sin_cliente_identificable: boolean;
            /** Ultima Visita */
            ultima_visita: string | null;
        };
        /** ClienteOut */
        ClienteOut: {
            /** Canales */
            canales: components["schemas"]["CanalClienteOut"][];
            /** Channel */
            channel: string | null;
            /** Created At */
            created_at: string | null;
            /** Deleted At */
            deleted_at: string | null;
            /** Email */
            email: string | null;
            /** Extra Data */
            extra_data: {
                [key: string]: unknown;
            } | null;
            /** Id */
            id: string;
            /** Name */
            name: string | null;
            /** Notas */
            notas: string | null;
            /** Phone */
            phone: string | null;
            /** Sin Cliente Identificable */
            sin_cliente_identificable: boolean;
            /** Telefono Sin Comprobar */
            telefono_sin_comprobar: boolean;
        };
        /** ClienteParaRecuperarOut */
        ClienteParaRecuperarOut: {
            /** Customer Name */
            customer_name: string;
            /** Dias Desde Ultima */
            dias_desde_ultima: number;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /** Enviado */
            enviado: boolean;
            /** Enviado At */
            enviado_at: string | null;
            /** Intervalo Dias */
            intervalo_dias: number;
            /**
             * Ultima Visita
             * Format: date
             */
            ultima_visita: string;
        };
        /** ConfirmacionTelefono */
        ConfirmacionTelefono: {
            /** Telefono */
            telefono: string;
        };
        /** ConfirmarCambioEmailIn */
        ConfirmarCambioEmailIn: {
            /** Token */
            token: string;
        };
        /** ConfirmarCambioEmailOut */
        ConfirmarCambioEmailOut: {
            /** Email Cambiado */
            email_cambiado: boolean;
            /** Otras Sesiones Cerradas */
            otras_sesiones_cerradas: boolean;
        };
        /** ContextoNegocioOut */
        ContextoNegocioOut: {
            /** Is Owner */
            is_owner: boolean;
            /** Permisos */
            permisos: string[];
            /** Tenant Id */
            tenant_id: string;
        };
        /** ContrasenaActualIn */
        ContrasenaActualIn: {
            /** Contrasena Actual */
            contrasena_actual: string;
        };
        /** CuentaOut */
        CuentaOut: {
            /** User Id */
            user_id: string;
        };
        /** CuerpoCallback */
        CuerpoCallback: {
            /**
             * Code
             * @default
             */
            code: string;
            /**
             * Error
             * @default
             */
            error: string;
            /**
             * State
             * @default
             */
            state: string;
        };
        /** DesconexionOut */
        DesconexionOut: {
            /** Conectado */
            conectado: boolean;
            /** Habia Conexion */
            habia_conexion: boolean;
            /** Profesional Id */
            profesional_id: string;
        };
        /** DestinatarioDeTareaOut */
        DestinatarioDeTareaOut: {
            /** Customer Name */
            customer_name: string;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /** Enviado */
            enviado: boolean;
            /** Enviado At */
            enviado_at: string | null;
        };
        /** DestinatarioOut */
        DestinatarioOut: {
            /** Canal Email */
            canal_email: boolean;
            /** Canal Whatsapp */
            canal_whatsapp: boolean;
            /** Email */
            email: string | null;
            /** Es Default */
            es_default: boolean;
            /** Es Yo */
            es_yo: boolean | null;
            /** Id */
            id: string;
            /** Is Owner */
            is_owner: boolean;
            /** Nombre */
            nombre: string | null;
            /** Puede Recibir */
            puede_recibir: boolean;
            /** Recibe Avisos */
            recibe_avisos: boolean;
            /** Recibe Por Email */
            recibe_por_email: boolean;
        };
        /** DetalleErrorOut */
        DetalleErrorOut: {
            /** Codigo */
            codigo: string;
            /** Mensaje */
            mensaje: string;
        };
        /** EdicionCliente */
        EdicionCliente: {
            /** Email */
            email?: string | null;
            /** Extra Data */
            extra_data?: {
                [key: string]: unknown;
            } | null;
            /** Name */
            name?: string | null;
            /** Notas */
            notas?: string | null;
            /** Phone */
            phone?: string | null;
        };
        /** EnlaceAnuladoOut */
        EnlaceAnuladoOut: {
            /** Enlace En Uso */
            enlace_en_uso: boolean;
        };
        /** EnrolarMFAOut */
        EnrolarMFAOut: {
            /** Factor Id */
            factor_id: string;
            /** Qr Code */
            qr_code: string;
            /** Secret */
            secret: string;
            /** Uri */
            uri: string;
        };
        /** EnvioCuerpo */
        EnvioCuerpo: {
            /** Aviso Hueco Id */
            aviso_hueco_id?: string | null;
            /** Booking Id */
            booking_id?: string | null;
            /** End Customer Id */
            end_customer_id?: string | null;
            /**
             * Tipo
             * @enum {string}
             */
            tipo: "recordatorio" | "cambio" | "aviso_hueco" | "recuperacion";
        };
        /** EnvioOut */
        EnvioOut: {
            /** Aviso Hueco Id */
            aviso_hueco_id: string | null;
            /** Booking Id */
            booking_id: string | null;
            /**
             * Confirmado At
             * Format: date-time
             */
            confirmado_at: string;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Tipo
             * @enum {string}
             */
            tipo: "recordatorio" | "cambio" | "aviso_hueco" | "recuperacion";
        };
        /** ErrorOut */
        ErrorOut: {
            detail: components["schemas"]["DetalleErrorOut"];
        };
        /** EspacioLibreOut */
        EspacioLibreOut: {
            /**
             * End At
             * Format: date-time
             */
            end_at: string;
            /** Ofrecible */
            ofrecible: boolean;
            /** Personas En Espera */
            personas_en_espera: number;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
        };
        /** EstadoCalendarOut */
        EstadoCalendarOut: {
            /** Conectado */
            conectado: boolean;
            /** Conectado Desde */
            conectado_desde: string | null;
            /** Google Configurado */
            google_configurado: boolean;
            /** Profesional Id */
            profesional_id: string;
            /** Puede Conectar */
            puede_conectar: boolean;
            retiro: components["schemas"]["RetiroCalendarOut"] | null;
        };
        /** EstadoCalendarioOut */
        EstadoCalendarioOut: {
            /** Estado */
            estado: string;
        };
        /** EstadoStaffOut */
        EstadoStaffOut: {
            /** Id */
            id: string;
            /** Is Active */
            is_active: boolean;
            /** Is Owner */
            is_owner: boolean;
        };
        /** FijarContrasenaIn */
        FijarContrasenaIn: {
            /** Codigo */
            codigo?: string | null;
            /** Password */
            password: string;
            /** Token Hash */
            token_hash: string;
            /** Turnstile Token */
            turnstile_token?: string | null;
        };
        /** FijarContrasenaOut */
        FijarContrasenaOut: {
            /** Contrasena Cambiada */
            contrasena_cambiada: boolean;
            /** Otras Sesiones Cerradas */
            otras_sesiones_cerradas: boolean;
        };
        /** HoyOut */
        HoyOut: {
            /**
             * Ahora
             * Format: date-time
             */
            ahora: string;
            /** Apertura */
            apertura: string | null;
            /** Cerrado */
            cerrado: boolean;
            /** Cierre */
            cierre: string | null;
            /**
             * Dia
             * Format: date
             */
            dia: string;
            hueco: components["schemas"]["HuecoDeHoyOut"] | null;
            /** Onda */
            onda: components["schemas"]["MediaHoraOut"][];
            /** Tareas */
            tareas: (components["schemas"]["TareaSinAtencionOut"] | components["schemas"]["TareaAprobarOut"] | components["schemas"]["TareaHuecoOut"] | components["schemas"]["TareaConfirmarOut"] | components["schemas"]["TareaRecuperarOut"])[];
            titular: components["schemas"]["TitularOut"];
            /** Zona Horaria */
            zona_horaria: string;
        };
        /** HuecoDeHoyOut */
        HuecoDeHoyOut: {
            /**
             * End At
             * Format: date-time
             */
            end_at: string;
            /** Personas En Espera */
            personas_en_espera: number;
            /**
             * Professional Id
             * Format: uuid
             */
            professional_id: string;
            /** Professional Name */
            professional_name: string;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
        };
        /** IntervaloOut */
        IntervaloOut: {
            /**
             * End At
             * Format: date-time
             */
            end_at: string;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
        };
        /** Invitacion */
        Invitacion: {
            /** Email */
            email: string;
            /** Nombre */
            nombre?: unknown;
            /** Permission Keys */
            permission_keys?: string[];
        };
        /** InvitacionAceptadaOut */
        InvitacionAceptadaOut: {
            /** Tenant Id */
            tenant_id: string;
            /** Ya Era Parte */
            ya_era_parte: boolean;
        };
        /** InvitacionOut */
        InvitacionOut: {
            /** Creado */
            creado: boolean;
            /** Tenant User Id */
            tenant_user_id: string;
        };
        /** InvitacionPendienteOut */
        InvitacionPendienteOut: {
            /** Id */
            id: string;
            /** Nombre */
            nombre: string;
        };
        /** InvitacionesOut */
        InvitacionesOut: {
            /** Invitaciones */
            invitaciones: components["schemas"]["InvitacionPendienteOut"][];
        };
        /** ListaClientesOut */
        ListaClientesOut: {
            /** Clientes */
            clientes: components["schemas"]["ClienteListadoOut"][];
            /** Limite */
            limite: number;
            /** Offset */
            offset: number;
        };
        /** ListaEsperaOut */
        ListaEsperaOut: {
            /** Limite */
            limite: number;
            /** Offset */
            offset: number;
            /** Pedidos */
            pedidos: components["schemas"]["PedidoEnEsperaOut"][];
        };
        /** ListaPacksOut */
        ListaPacksOut: {
            /** Limite */
            limite: number;
            /** Offset */
            offset: number;
            /** Packs */
            packs: components["schemas"]["PackOut"][];
        };
        /** ListaStaffOut */
        ListaStaffOut: {
            /** Staff */
            staff: components["schemas"]["StaffItemOut"][];
        };
        /** ListaTurnosOut */
        ListaTurnosOut: {
            /** Limite */
            limite: number;
            /** Offset */
            offset: number;
            /** Turnos */
            turnos: components["schemas"]["TurnoListadoOut"][];
        };
        /** LoginIn */
        LoginIn: {
            /** Email */
            email: string;
            /** Password */
            password: string;
            /** Tenant User Id */
            tenant_user_id?: string | null;
            /** Turnstile Token */
            turnstile_token?: string | null;
        };
        /** MFAVerificadaOut */
        MFAVerificadaOut: {
            /** Expira En */
            expira_en: number;
            /**
             * Siguiente Paso
             * @constant
             */
            siguiente_paso: "listo";
        };
        /** MediaHoraOut */
        MediaHoraOut: {
            /** Activos */
            activos: number;
            /**
             * End At
             * Format: date-time
             */
            end_at: string;
            /** Hueco */
            hueco: boolean;
            /** Nivel */
            nivel: ("alta" | "baja") | null;
            /** Ocupados */
            ocupados: number;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
        };
        /** MoverTurno */
        MoverTurno: {
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
        };
        /** NegocioOut */
        NegocioOut: {
            /** Id */
            id: string;
            /** Is Owner */
            is_owner: boolean;
            /** Nombre */
            nombre: string;
        };
        /** NegociosOut */
        NegociosOut: {
            /** Negocios */
            negocios: components["schemas"]["NegocioOut"][];
        };
        /** NoPasadoOut */
        NoPasadoOut: {
            /** Motivo */
            motivo: string;
            /**
             * Turno Id
             * Format: uuid
             */
            turno_id: string;
        };
        /** OwnerCuerpo */
        OwnerCuerpo: {
            /** Is Owner */
            is_owner: boolean;
        };
        /** PackOut */
        PackOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /** Expires At */
            expires_at: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Origin */
            origin: string;
            /** Payment Status */
            payment_status: string;
            /**
             * Service Id
             * Format: uuid
             */
            service_id: string;
            /** Total Sessions */
            total_sessions: number;
            /** Used Sessions */
            used_sessions: number;
        };
        /** PasadoOut */
        PasadoOut: {
            /** Aviso */
            aviso: string;
            calendario: components["schemas"]["EstadoCalendarioOut"];
            /** Calendario Anterior */
            calendario_anterior: string | null;
            /**
             * Profesional Id
             * Format: uuid
             */
            profesional_id: string;
            /** Profesional Name */
            profesional_name: string;
            /**
             * Turno Id
             * Format: uuid
             */
            turno_id: string;
        };
        /** PasarOut */
        PasarOut: {
            /** No Pasados */
            no_pasados: components["schemas"]["NoPasadoOut"][];
            /** Pasados */
            pasados: components["schemas"]["PasadoOut"][];
            /** Restantes */
            restantes: number;
            /** Tope */
            tope: number;
        };
        /** PasarTurnos */
        PasarTurnos: {
            /** Asignaciones */
            asignaciones: components["schemas"]["Asignacion"][];
        };
        /** PedidoEnEsperaOut */
        PedidoEnEsperaOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Customer Name */
            customer_name: string | null;
            /** Customer Phone */
            customer_phone: string | null;
            /**
             * Dia
             * Format: date
             */
            dia: string;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /** Franja */
            franja: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Professional Id */
            professional_id: string | null;
            /** Professional Name */
            professional_name: string | null;
            /**
             * Service Id
             * Format: uuid
             */
            service_id: string;
            /** Service Name */
            service_name: string;
        };
        /** PedirRecuperacionIn */
        PedirRecuperacionIn: {
            /** Email */
            email: string;
            /** Turnstile Token */
            turnstile_token?: string | null;
        };
        /** PedirRecuperacionOut */
        PedirRecuperacionOut: {
            /** Enviado */
            enviado: boolean;
        };
        /** PermisosCuerpo */
        PermisosCuerpo: {
            /** Permission Keys */
            permission_keys: string[];
        };
        /** PermisosStaffOut */
        PermisosStaffOut: {
            /** Id */
            id: string;
            /** Permission Keys */
            permission_keys: string[];
        };
        /** PersonaOut */
        PersonaOut: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Name */
            name: string;
        };
        /** ProfesionalEnAgendaOut */
        ProfesionalEnAgendaOut: {
            /** Libres */
            libres: components["schemas"]["EspacioLibreOut"][];
            /**
             * Professional Id
             * Format: uuid
             */
            professional_id: string;
            /** Professional Name */
            professional_name: string;
            /** Ventanas */
            ventanas: components["schemas"]["IntervaloOut"][];
        };
        /** ProfesionalIn */
        ProfesionalIn: {
            /**
             * Is Active
             * @default true
             */
            is_active: boolean;
            /** Name */
            name: string;
            /** Tenant User Id */
            tenant_user_id?: string | null;
        };
        /** ProfesionalListadoOut */
        ProfesionalListadoOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Active */
            is_active: boolean;
            /** Name */
            name: string;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
            /** Tenant User Id */
            tenant_user_id: string | null;
            /** Turnos Sin Resolver */
            turnos_sin_resolver: number | null;
        };
        /** ProfesionalOut */
        ProfesionalOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Active */
            is_active: boolean;
            /** Name */
            name: string;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
            /** Tenant User Id */
            tenant_user_id: string | null;
        };
        /** ProfesionalParche */
        ProfesionalParche: {
            /** Is Active */
            is_active?: boolean | null;
            /** Name */
            name?: string | null;
            /** Tenant User Id */
            tenant_user_id?: string | null;
        };
        /** ProfesionalSinAtencionOut */
        ProfesionalSinAtencionOut: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Name */
            name: string;
        };
        /** RechazoTurno */
        RechazoTurno: {
            /** Motivo */
            motivo?: string | null;
        };
        /** RefrescoOut */
        RefrescoOut: {
            /** Expira En */
            expira_en: number;
        };
        /** ReglaIn */
        ReglaIn: {
            /** Day Of Week */
            day_of_week: number;
            /**
             * End Time
             * Format: time
             */
            end_time: string;
            /**
             * Professional Id
             * Format: uuid
             */
            professional_id: string;
            /**
             * Start Time
             * Format: time
             */
            start_time: string;
        };
        /** ReglaOut */
        ReglaOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Day Of Week */
            day_of_week: number;
            /**
             * End Time
             * Format: time
             */
            end_time: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Professional Id
             * Format: uuid
             */
            professional_id: string;
            /**
             * Start Time
             * Format: time
             */
            start_time: string;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
        };
        /** ReglaParche */
        ReglaParche: {
            /** Day Of Week */
            day_of_week?: number | null;
            /** End Time */
            end_time?: string | null;
            /** Start Time */
            start_time?: string | null;
        };
        /** ResultadoCallbackOut */
        ResultadoCallbackOut: {
            /** Profesional Id */
            profesional_id: string;
            /** Resultado */
            resultado: string;
        };
        /** RetiroCalendarOut */
        RetiroCalendarOut: {
            /** Cerrado */
            cerrado: string | null;
            /**
             * Desde
             * Format: date-time
             */
            desde: string;
            /**
             * Estado
             * @enum {string}
             */
            estado: "pendiente" | "completo" | "vencido" | "sin_revocar";
            /** Eventos Sin Borrar */
            eventos_sin_borrar: number;
        };
        /** SaludOut */
        SaludOut: {
            /** Commit */
            commit: string;
            /** Estado */
            estado: string;
        };
        /** ServicioDeProfesionalIn */
        ServicioDeProfesionalIn: {
            /**
             * Confirmation Mode
             * @enum {string}
             */
            confirmation_mode: "auto" | "approval" | "deposit";
        };
        /** ServicioIn */
        ServicioIn: {
            /**
             * Article
             * @default un
             * @enum {string}
             */
            article: "un" | "una" | "unos" | "unas";
            /** Deposit Amount */
            deposit_amount?: number | string | null;
            /** Duration Minutes */
            duration_minutes: number;
            /**
             * Is Active
             * @default true
             */
            is_active: boolean;
            /** Name */
            name: string;
            /** Price */
            price: number | string;
        };
        /** ServicioOut */
        ServicioOut: {
            /** Article */
            article: string;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Deposit Amount */
            deposit_amount: number | null;
            /** Duration Minutes */
            duration_minutes: number;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Active */
            is_active: boolean;
            /** Name */
            name: string;
            /** Price */
            price: number;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
        };
        /** ServicioParche */
        ServicioParche: {
            /** Article */
            article?: ("un" | "una" | "unos" | "unas") | null;
            /** Deposit Amount */
            deposit_amount?: number | string | null;
            /** Duration Minutes */
            duration_minutes?: number | null;
            /** Is Active */
            is_active?: boolean | null;
            /** Name */
            name?: string | null;
            /** Price */
            price?: number | string | null;
        };
        /** SesionOut */
        SesionOut: {
            /** Aal */
            aal: string;
            /** Factor Mfa Id */
            factor_mfa_id?: string | null;
            /** Is Owner */
            is_owner?: boolean | null;
            /** Permisos */
            permisos?: string[] | null;
            /** Tenant Id */
            tenant_id?: string | null;
            /** User Id */
            user_id: string;
        };
        /** SettingsLocalOut */
        SettingsLocalOut: {
            /** Booking Approval Timeout Hours */
            booking_approval_timeout_hours?: number | null;
            /** Booking Max Active Per Customer */
            booking_max_active_per_customer?: number | null;
            /** Booking Max Advance Days */
            booking_max_advance_days?: number | null;
            /** Booking Max Per Hour */
            booking_max_per_hour?: number | null;
            /** Booking Min Notice Minutes */
            booking_min_notice_minutes?: number | null;
            /** Cancelacion Plazo Horas */
            cancelacion_plazo_horas?: number | null;
            /** Color Principal */
            color_principal?: string | null;
            /** Color Secundario */
            color_secundario?: string | null;
            /** End Customer Extra Fields */
            end_customer_extra_fields?: (string | components["schemas"]["CampoExtraOut"])[] | null;
            /** Local Contacto */
            local_contacto?: string | null;
            /** Local Direccion */
            local_direccion?: string | null;
            /** Local Horarios */
            local_horarios?: string | string[] | null;
            /** Logo Ruta */
            logo_ruta?: string | null;
        } & {
            [key: string]: unknown;
        };
        /** SettingsOut */
        SettingsOut: {
            /** Logo Url */
            logo_url?: string | null;
            settings: components["schemas"]["SettingsLocalOut"];
        };
        /** SettingsParche */
        SettingsParche: {
            /** Settings */
            settings: {
                [key: string]: unknown;
            };
        };
        /** SiguientePasoOut */
        SiguientePasoOut: {
            /** Expira En */
            expira_en: number;
            /** Factor Id */
            factor_id?: string | null;
            /**
             * Siguiente Paso
             * @enum {string}
             */
            siguiente_paso: "verificar_mfa" | "enrolar_mfa" | "listo";
        };
        /** SinTelefonoOut */
        SinTelefonoOut: {
            /** Customer Name */
            customer_name: string | null;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
        };
        /** SolicitarCambioEmailIn */
        SolicitarCambioEmailIn: {
            /** Contrasena Actual */
            contrasena_actual: string;
            /** Email Nuevo */
            email_nuevo: string;
        };
        /** SolicitarCambioEmailOut */
        SolicitarCambioEmailOut: {
            /** Enviado */
            enviado: boolean;
            /** Vigencia Horas */
            vigencia_horas: number;
        };
        /** StaffItemOut */
        StaffItemOut: {
            /** Created At */
            created_at: string;
            /** Email */
            email: string | null;
            /** Es Yo */
            es_yo: boolean | null;
            /** Id */
            id: string;
            /** Invitacion Pendiente */
            invitacion_pendiente: boolean;
            /** Is Active */
            is_active: boolean;
            /** Is Owner */
            is_owner: boolean;
            /** Nombre */
            nombre: string | null;
            /** Permission Keys */
            permission_keys: string[];
        };
        /** TareaAprobarOut */
        TareaAprobarOut: {
            /** Cambios */
            cambios: number;
            /** Cantidad */
            cantidad: number;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            tipo: "aprobar";
            /** Turnos Nuevos */
            turnos_nuevos: number;
            /**
             * Vence At
             * Format: date-time
             */
            vence_at: string;
        };
        /** TareaConfirmarOut */
        TareaConfirmarOut: {
            /** Cantidad */
            cantidad: number;
            /** Destinatarios */
            destinatarios: components["schemas"]["TurnoSinConfirmarOut"][];
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            tipo: "confirmar";
        };
        /** TareaHuecoOut */
        TareaHuecoOut: {
            /** Cantidad */
            cantidad: number;
            /** Destinatarios */
            destinatarios: components["schemas"]["DestinatarioDeTareaOut"][];
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            tipo: "hueco";
        };
        /** TareaRecuperarOut */
        TareaRecuperarOut: {
            /** Cantidad */
            cantidad: number;
            /** Destinatarios */
            destinatarios: components["schemas"]["ClienteParaRecuperarOut"][];
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            tipo: "recuperar";
        };
        /** TareaSinAtencionOut */
        TareaSinAtencionOut: {
            /** Cantidad */
            cantidad: number;
            /**
             * Primero At
             * Format: date-time
             */
            primero_at: string;
            /** Profesionales */
            profesionales: components["schemas"]["ProfesionalSinAtencionOut"][];
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            tipo: "sin_atencion";
        };
        /** TitularOut */
        TitularOut: {
            /** Hora */
            hora: string | null;
            /** Linea1 */
            linea1: string;
            /** Linea2 */
            linea2: string;
            /**
             * Situacion
             * @enum {string}
             */
            situacion: "sin_turnos" | "cerrado" | "todo_lleno" | "todo_flojo" | "tranqui_a_full" | "a_full_a_tranqui" | "parejo";
            /** Turnos */
            turnos: number;
        };
        /** TurnoCambiadoOut */
        TurnoCambiadoOut: {
            /** Aviso */
            aviso: string;
            /** Booking Pack Id */
            booking_pack_id: string | null;
            calendario: components["schemas"]["CalendarioOut"];
            /** Cambio Pendiente Expira At */
            cambio_pendiente_expira_at: string | null;
            /** Customer Name */
            customer_name: string | null;
            /** Customer Phone */
            customer_phone: string | null;
            /** Deposit Status */
            deposit_status: string;
            /**
             * End At
             * Format: date-time
             */
            end_at: string;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /** Ends At Propuesto */
            ends_at_propuesto: string | null;
            /** Google Calendar Event Id */
            google_calendar_event_id: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Pending Expires At */
            pending_expires_at: string | null;
            /**
             * Professional Id
             * Format: uuid
             */
            professional_id: string;
            /** Professional Name */
            professional_name: string;
            /**
             * Service Id
             * Format: uuid
             */
            service_id: string;
            /** Service Name */
            service_name: string;
            /** Sin Cliente Identificable */
            sin_cliente_identificable: boolean;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
            /** Starts At Propuesto */
            starts_at_propuesto: string | null;
            /** Status */
            status: string;
        };
        /** TurnoCanceladoEnBloqueOut */
        TurnoCanceladoEnBloqueOut: {
            /** Aviso */
            aviso: string;
            calendario: components["schemas"]["CalendarioOut"];
            /**
             * Id
             * Format: uuid
             */
            id: string;
        };
        /** TurnoDetalleOut */
        TurnoDetalleOut: {
            /** Booking Pack Id */
            booking_pack_id: string | null;
            /** Cambio Pendiente Expira At */
            cambio_pendiente_expira_at: string | null;
            /** Cliente Confirmo */
            cliente_confirmo: boolean;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Customer Name */
            customer_name: string | null;
            /** Customer Phone */
            customer_phone: string | null;
            /** Deposit Status */
            deposit_status: string;
            /**
             * End At
             * Format: date-time
             */
            end_at: string;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /** Ends At Propuesto */
            ends_at_propuesto: string | null;
            /** Enlace En Uso */
            enlace_en_uso: boolean;
            /** Google Calendar Event Id */
            google_calendar_event_id: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Notas */
            notas: string | null;
            /** Pending Expires At */
            pending_expires_at: string | null;
            /**
             * Professional Id
             * Format: uuid
             */
            professional_id: string;
            /** Professional Name */
            professional_name: string;
            /** Recordatorio Enviado */
            recordatorio_enviado: boolean;
            /** Service Duration Minutes */
            service_duration_minutes: number;
            /**
             * Service Id
             * Format: uuid
             */
            service_id: string;
            /** Service Name */
            service_name: string;
            /** Service Price */
            service_price: number;
            /** Sin Cliente Identificable */
            sin_cliente_identificable: boolean;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
            /** Starts At Propuesto */
            starts_at_propuesto: string | null;
            /** Status */
            status: string;
        };
        /** TurnoFuturoOut */
        TurnoFuturoOut: {
            /** Cambio Pendiente */
            cambio_pendiente: boolean;
            /** Customer Name */
            customer_name: string | null;
            /**
             * End At
             * Format: date-time
             */
            end_at: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Pueden Tomarlo */
            pueden_tomarlo: components["schemas"]["PersonaOut"][];
            /**
             * Service Id
             * Format: uuid
             */
            service_id: string;
            /** Service Name */
            service_name: string;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
            /** Status */
            status: string;
        };
        /** TurnoListadoOut */
        TurnoListadoOut: {
            /** Booking Pack Id */
            booking_pack_id: string | null;
            /** Cambio Pendiente Expira At */
            cambio_pendiente_expira_at: string | null;
            /** Cliente Confirmo */
            cliente_confirmo: boolean;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Customer Name */
            customer_name: string | null;
            /** Deposit Status */
            deposit_status: string;
            /**
             * End At
             * Format: date-time
             */
            end_at: string;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /** Ends At Propuesto */
            ends_at_propuesto: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Pending Expires At */
            pending_expires_at: string | null;
            /**
             * Professional Id
             * Format: uuid
             */
            professional_id: string;
            /** Professional Name */
            professional_name: string;
            /** Recordatorio Enviado */
            recordatorio_enviado: boolean;
            /**
             * Service Id
             * Format: uuid
             */
            service_id: string;
            /** Service Name */
            service_name: string;
            /** Sin Cliente Identificable */
            sin_cliente_identificable: boolean;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
            /** Starts At Propuesto */
            starts_at_propuesto: string | null;
            /** Status */
            status: string;
        };
        /** TurnoSinConfirmarOut */
        TurnoSinConfirmarOut: {
            /**
             * Booking Id
             * Format: uuid
             */
            booking_id: string;
            /** Customer Name */
            customer_name: string;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /** Enviado */
            enviado: boolean;
            /** Enviado At */
            enviado_at: string | null;
            /** Professional Name */
            professional_name: string;
            /** Service Name */
            service_name: string;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
        };
        /** TurnosFuturosOut */
        TurnosFuturosOut: {
            /** Tope */
            tope: number;
            /** Total */
            total: number;
            /** Turnos */
            turnos: components["schemas"]["TurnoFuturoOut"][];
        };
        /** UnionAnticipadaOut */
        UnionAnticipadaOut: {
            /** Email */
            email: string | null;
            /** En Conflicto */
            en_conflicto: boolean;
        };
        /** UnionClientes */
        UnionClientes: {
            /**
             * Absorber Id
             * Format: uuid
             */
            absorber_id: string;
            /** Email Mostrado */
            email_mostrado: string | null;
        };
        /** UnionClientesOut */
        UnionClientesOut: {
            /** Absorbida Id */
            absorbida_id: string;
            /** Avisos */
            avisos: number;
            /** Canales */
            canales: number;
            cliente: components["schemas"]["ClienteOut"];
            /** Packs */
            packs: number;
            /** Registros Envio */
            registros_envio: number;
            /** Turnos */
            turnos: number;
        };
        /** UrlConexionOut */
        UrlConexionOut: {
            /** Url */
            url: string;
        };
        /** VerificarMFAIn */
        VerificarMFAIn: {
            /** Codigo */
            codigo: string;
            /**
             * Factor Id
             * Format: uuid
             */
            factor_id: string;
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
    ver_agenda_agenda_get: {
        parameters: {
            query: {
                dia: string;
            };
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
                    "application/json": components["schemas"]["AgendaOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    cuenta_auth_cuenta_get: {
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
                    "application/json": components["schemas"]["CuentaOut"];
                };
            };
        };
    };
    aceptar_invitacion_auth_invitacion_aceptar_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AceptarInvitacionIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SiguientePasoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    invitaciones_de_la_cuenta_auth_invitaciones_get: {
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
                    "application/json": components["schemas"]["InvitacionesOut"];
                };
            };
        };
    };
    aceptar_invitacion_pendiente_auth_invitaciones__tenant_user_id__aceptar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_user_id: string;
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
                    "application/json": components["schemas"]["InvitacionAceptadaOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    login_auth_login_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LoginIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SiguientePasoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    logout_auth_logout_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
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
        };
    };
    enrolar_mfa_auth_mfa_enrolar_post: {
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
                    "application/json": components["schemas"]["EnrolarMFAOut"];
                };
            };
        };
    };
    verificar_mfa_auth_mfa_verificar_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["VerificarMFAIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MFAVerificadaOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    negocios_de_la_cuenta_auth_negocios_get: {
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
                    "application/json": components["schemas"]["NegociosOut"];
                };
            };
        };
    };
    entrar_al_negocio_auth_negocios__tenant_id__entrar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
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
                    "application/json": components["schemas"]["ContextoNegocioOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    pedir_recuperacion_auth_recuperar_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PedirRecuperacionIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PedirRecuperacionOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    fijar_contrasena_auth_recuperar_confirmar_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FijarContrasenaIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FijarContrasenaOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    refrescar_auth_refrescar_post: {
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
                    "application/json": components["schemas"]["RefrescoOut"];
                };
            };
        };
    };
    sesion_auth_sesion_get: {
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
                    "application/json": components["schemas"]["SesionOut"];
                };
            };
        };
    };
    listar_bloqueos_bloqueos_disponibilidad_get: {
        parameters: {
            query?: {
                professional_id?: string | null;
                desde?: string | null;
                hasta?: string | null;
                limite?: number;
                offset?: number;
            };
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
                    "application/json": components["schemas"]["BloqueoOut"][];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    crear_bloqueo_bloqueos_disponibilidad_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BloqueoIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BloqueoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    ver_bloqueo_bloqueos_disponibilidad__bloqueo_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                bloqueo_id: string;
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
                    "application/json": components["schemas"]["BloqueoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    borrar_bloqueo_bloqueos_disponibilidad__bloqueo_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                bloqueo_id: string;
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
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    modificar_bloqueo_bloqueos_disponibilidad__bloqueo_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                bloqueo_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BloqueoParche"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BloqueoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    callback_calendar_callback_get: {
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
                    "application/json": unknown;
                };
            };
        };
    };
    callback_json_calendar_callback_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CuerpoCallback"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ResultadoCallbackOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    listar_clientes_get: {
        parameters: {
            query?: {
                busqueda?: string | null;
                limite?: number;
                offset?: number;
            };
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
                    "application/json": components["schemas"]["ListaClientesOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    alta_clientes_post: {
        parameters: {
            query?: never;
            header?: {
                "idempotency-key"?: string | null;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AltaCliente"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ClienteOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    detalle_clientes__cliente_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                cliente_id: string;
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
                    "application/json": components["schemas"]["ClienteFichaOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    editar_clientes__cliente_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                cliente_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EdicionCliente"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ClienteOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    anonimizar_clientes__cliente_id__anonimizar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                cliente_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["ContrasenaActualIn"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AnonimizacionOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    confirmar_telefono_clientes__cliente_id__telefono_confirmar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                cliente_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ConfirmacionTelefono"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ClienteOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    anticipar_union_clientes__cliente_id__unir_get: {
        parameters: {
            query: {
                absorber_id: string;
            };
            header?: never;
            path: {
                cliente_id: string;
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
                    "application/json": components["schemas"]["UnionAnticipadaOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    unir_clientes__cliente_id__unir_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                cliente_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UnionClientes"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UnionClientesOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    cambiar_contrasena_cuenta_contrasena_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CambiarContrasenaIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CambiarContrasenaOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    solicitar_cambio_email_cuenta_email_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SolicitarCambioEmailIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SolicitarCambioEmailOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    confirmar_cambio_email_cuenta_email_confirmar_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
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
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConfirmarCambioEmailOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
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
    ver_hoy_hoy_get: {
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
                    "application/json": components["schemas"]["HoyOut"];
                };
            };
        };
    };
    listar_lista_espera_get: {
        parameters: {
            query?: {
                dia?: string | null;
                limite?: number;
                offset?: number;
            };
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
                    "application/json": components["schemas"]["ListaEsperaOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    dar_de_baja_lista_espera__pedido_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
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
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    modificar_apariencia_local_apariencia_patch: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AparienciaParche"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SettingsOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    leer_avisos_local_avisos_get: {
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
                    "application/json": components["schemas"]["AvisosOut"];
                };
            };
        };
    };
    cambiar_avisos_local_avisos_put: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AvisosCuerpo"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AvisosOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    subir_logo_local_logo_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/octet-stream": string;
                "image/jpeg": string;
                "image/png": string;
                "image/webp": string;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SettingsOut"];
                };
            };
        };
    };
    borrar_logo_local_logo_delete: {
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
                    "application/json": components["schemas"]["SettingsOut"];
                };
            };
        };
    };
    leer_settings_local_settings_get: {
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
                    "application/json": components["schemas"]["SettingsOut"];
                };
            };
        };
    };
    modificar_settings_local_settings_patch: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SettingsParche"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SettingsOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    borrador_cambio_mensajes_borradores_cambio_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BorradorDeTurno"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BorradorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    borradores_hueco_mensajes_borradores_hueco_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BorradorDeHueco"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BorradoresDeHuecoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    borrador_recordatorio_mensajes_borradores_recordatorio_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BorradorDeTurno"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BorradorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    borrador_recuperacion_mensajes_borradores_recuperacion_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BorradorDeRecuperacion"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BorradorOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    confirmar_envio_mensajes_envios_post: {
        parameters: {
            query?: never;
            header?: {
                "idempotency-key"?: string | null;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EnvioCuerpo"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EnvioOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    listar_los_packs_packs_get: {
        parameters: {
            query?: {
                end_customer_id?: string | null;
                limite?: number;
                offset?: number;
            };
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
                    "application/json": components["schemas"]["ListaPacksOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    asignar_pack_packs_post: {
        parameters: {
            query?: never;
            header?: {
                "idempotency-key"?: string | null;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AltaPack"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PackOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    listar_los_profesionales_profesionales_get: {
        parameters: {
            query?: {
                incluir_inactivos?: boolean;
                limite?: number;
                offset?: number;
            };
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
                    "application/json": components["schemas"]["ProfesionalListadoOut"][];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    crear_profesional_profesionales_post: {
        parameters: {
            query?: never;
            header?: {
                "idempotency-key"?: string | null;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProfesionalIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProfesionalOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    ver_profesional_profesionales__profesional_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                profesional_id: string;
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
                    "application/json": components["schemas"]["ProfesionalOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    borrar_profesional_profesionales__profesional_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                profesional_id: string;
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
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    modificar_profesional_profesionales__profesional_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                profesional_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProfesionalParche"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProfesionalOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    servicios_del_profesional_profesionales__profesional_id__servicios_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                profesional_id: string;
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
                    "application/json": components["schemas"]["AsignacionOut"][];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    asignar_servicio_profesionales__profesional_id__servicios__servicio_id__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                profesional_id: string;
                servicio_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ServicioDeProfesionalIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AsignacionOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    quitar_servicio_profesionales__profesional_id__servicios__servicio_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                profesional_id: string;
                servicio_id: string;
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
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    turnos_futuros_profesionales__profesional_id__turnos_futuros_get: {
        parameters: {
            query?: {
                limite?: number;
                desde?: number;
                turno_id?: string[] | null;
            };
            header?: never;
            path: {
                profesional_id: string;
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
                    "application/json": components["schemas"]["TurnosFuturosOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    pasar_profesionales__profesional_id__turnos_futuros_pasar_post: {
        parameters: {
            query?: never;
            header?: {
                "idempotency-key"?: string | null;
            };
            path: {
                profesional_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PasarTurnos"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PasarOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    estado_profesionales__professional_id__calendar_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                professional_id: string;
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
                    "application/json": components["schemas"]["EstadoCalendarOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    desconectar_profesionales__professional_id__calendar_delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                professional_id: string;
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
                    "application/json": components["schemas"]["DesconexionOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    iniciar_profesionales__professional_id__calendar_conexion_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                professional_id: string;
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
                    "application/json": components["schemas"]["UrlConexionOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    listar_reglas_reglas_disponibilidad_get: {
        parameters: {
            query?: {
                professional_id?: string | null;
                limite?: number;
                offset?: number;
            };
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
                    "application/json": components["schemas"]["ReglaOut"][];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    crear_regla_reglas_disponibilidad_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReglaIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReglaOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    ver_regla_reglas_disponibilidad__regla_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                regla_id: string;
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
                    "application/json": components["schemas"]["ReglaOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    borrar_regla_reglas_disponibilidad__regla_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                regla_id: string;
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
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    modificar_regla_reglas_disponibilidad__regla_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                regla_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReglaParche"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ReglaOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    listar_los_servicios_servicios_get: {
        parameters: {
            query?: {
                incluir_inactivos?: boolean;
                limite?: number;
                offset?: number;
            };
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
                    "application/json": components["schemas"]["ServicioOut"][];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    crear_servicio_servicios_post: {
        parameters: {
            query?: never;
            header?: {
                "idempotency-key"?: string | null;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ServicioIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ServicioOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    ver_servicio_servicios__servicio_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                servicio_id: string;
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
                    "application/json": components["schemas"]["ServicioOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    borrar_servicio_servicios__servicio_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                servicio_id: string;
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
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    modificar_servicio_servicios__servicio_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                servicio_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ServicioParche"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ServicioOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    listar_staff_get: {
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
                    "application/json": components["schemas"]["ListaStaffOut"];
                };
            };
        };
    };
    invitar_staff_invitaciones_post: {
        parameters: {
            query?: never;
            header?: {
                "idempotency-key"?: string | null;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["Invitacion"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["InvitacionOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    desactivar_staff__staff_id__desactivar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                staff_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["BajaStaff"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EstadoStaffOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    cambiar_owner_staff__staff_id__owner_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                staff_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["OwnerCuerpo"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EstadoStaffOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    cambiar_permisos_staff__staff_id__permisos_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                staff_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PermisosCuerpo"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PermisosStaffOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    reactivar_staff__staff_id__reactivar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                staff_id: string;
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
                    "application/json": components["schemas"]["EstadoStaffOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    listar_turnos_get: {
        parameters: {
            query?: {
                desde?: string | null;
                hasta?: string | null;
                estado?: string[] | null;
                professional_id?: string | null;
                cambio_pendiente?: boolean;
                limite?: number;
                offset?: number;
            };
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
                    "application/json": components["schemas"]["ListaTurnosOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    crear_turnos_post: {
        parameters: {
            query?: never;
            header?: {
                "idempotency-key"?: string | null;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AltaTurno"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TurnoCambiadoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    cancelar_por_email_turnos_cancelar_por_email_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CancelacionEnBloque"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CancelacionEnBloqueOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    detalle_turnos__turno_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                turno_id: string;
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
                    "application/json": components["schemas"]["TurnoDetalleOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    aprobar_turnos__turno_id__aprobar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                turno_id: string;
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
                    "application/json": components["schemas"]["TurnoCambiadoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    aprobar_cambio_turnos__turno_id__cambio_aprobar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                turno_id: string;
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
                    "application/json": components["schemas"]["TurnoCambiadoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    rechazar_cambio_turnos__turno_id__cambio_rechazar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                turno_id: string;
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
                    "application/json": components["schemas"]["TurnoCambiadoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    cancelar_turnos__turno_id__cancelar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                turno_id: string;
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
                    "application/json": components["schemas"]["TurnoCambiadoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    completar_turnos__turno_id__completar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                turno_id: string;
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
                    "application/json": components["schemas"]["TurnoCambiadoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    anular_enlace_turnos__turno_id__enlace_anular_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                turno_id: string;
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
                    "application/json": components["schemas"]["EnlaceAnuladoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    mover_turnos__turno_id__mover_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                turno_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MoverTurno"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TurnoCambiadoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    rechazar_turnos__turno_id__rechazar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                turno_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["RechazoTurno"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TurnoCambiadoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
}
