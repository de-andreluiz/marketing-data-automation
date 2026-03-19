import os
import datetime
import unicodedata
import re
from unidecode import unidecode
import chardet
import ftfy
from secure_logging import app_logger

def get_size_format(size):
    """Formata o tamanho em bytes para um formato mais legível"""
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size < 1024.0:
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} TB"

def get_modified_time(file_path):
    """Retorna a data de modificação formatada"""
    try:
        t = os.path.getmtime(file_path)
        return datetime.datetime.fromtimestamp(t).strftime('%d/%m/%Y %H:%M')
    except:
        return "Data desconhecida"

def detect_encoding(text_bytes):
    """Detecta a codificação de bytes usando chardet"""
    if not isinstance(text_bytes, bytes):
        text_bytes = text_bytes.encode('latin1', 'replace')
    
    result = chardet.detect(text_bytes)
    app_logger.debug(f"Detecção de codificação: {result}")
    
    return result['encoding'] if result['confidence'] > 0.7 else 'latin1'

def remove_surrogates(text):
    """Remove caracteres surrogates e garante UTF-8 válido"""
    if not isinstance(text, str) and not isinstance(text, bytes):
        return "???"
    
    try:
        if isinstance(text, bytes):
            try:
                encoding = detect_encoding(text)
                app_logger.debug(f"Codificação detectada: {encoding}")
                
                decoded = text.decode(encoding, 'replace')
                
                fixed = ftfy.fix_text(decoded)
                app_logger.debug(f"Texto corrigido com ftfy: {repr(fixed)}")
                return fixed
            except Exception as e:
                app_logger.error(f"Erro ao decodificar bytes: {str(e)}")
                return text.decode('latin1', 'replace')
        
        fixed = ftfy.fix_text(text)
        
        normalized = unicodedata.normalize('NFC', fixed)
        
        result = ''.join(c if not (0xD800 <= ord(c) <= 0xDFFF) else '?' for c in normalized)
        
        try:
            result.encode('utf-8', 'surrogatepass').decode('utf-8')
        except UnicodeError:
            result = result.encode('utf-8', 'replace').decode('utf-8')
        
        return result
    except Exception as e:
        app_logger.error(f"Erro ao remover surrogates: {str(e)}")
        try:
            if isinstance(text, bytes):
                return text.decode('latin1', 'replace')
            return text.encode('utf-8', 'replace').decode('utf-8')
        except:
            return "???"

def sanitize_filename(filename):
    """Sanitiza o nome do arquivo preservando acentos e caracteres especiais"""
    try:
        cleaned = remove_surrogates(filename)
        
        invalid_chars = r'[\\/:*?"<>|\x00-\x1F]'
        safe_filename = re.sub(invalid_chars, '_', cleaned)
        
        if not safe_filename.strip():
            return 'arquivo_sem_nome'
            
        return safe_filename
    except:
        safe_name = ''
        for char in filename:
            if ord(char) < 32 or char in '\\/:*?"<>|':
                safe_name += '_'
            else:
                safe_name += char
        
        if not safe_name.strip():
            return 'arquivo_sem_nome'
        
        return remove_surrogates(safe_name)

def fix_windows_filename(filename):
    """Tenta corrigir a codificação de nomes de arquivo no Windows"""
    try:
        if isinstance(filename, bytes):
            app_logger.debug(f"Nome do arquivo em bytes: {repr(filename)}")
        else:
            app_logger.debug(f"Nome do arquivo: {repr(filename)}")
    except Exception as e:
        app_logger.error(f"Erro ao logar nome do arquivo: {str(e)}")
    
    try:
        if isinstance(filename, bytes):
            encoding = detect_encoding(filename)
            try:
                decoded = filename.decode(encoding)
                if '?' not in decoded:
                    app_logger.debug(f"Decodificado com {encoding}: {repr(decoded)}")
                    return ftfy.fix_text(decoded)
            except UnicodeError:
                pass
                
        if isinstance(filename, str):
            try:
                filename.encode('utf-8').decode('utf-8')
                fixed = ftfy.fix_text(filename)
                if fixed != filename:
                    app_logger.debug(f"Corrigido com ftfy: {repr(fixed)}")
                    return fixed
                return filename
            except UnicodeError:
                pass
        
        for encoding_attempt in ['cp1252', 'latin1', 'iso-8859-1', 'cp850']:
            try:
                if isinstance(filename, bytes):
                    decoded = filename.decode(encoding_attempt)
                else:
                    bytes_version = filename.encode('latin1', 'replace')
                    decoded = bytes_version.decode(encoding_attempt, 'replace')
                
                app_logger.debug(f"Decodificado com {encoding_attempt}: {repr(decoded)}")
                
                if '?' not in decoded and decoded != filename:
                    return ftfy.fix_text(decoded)
            except UnicodeError as e:
                app_logger.debug(f"Erro ao decodificar com {encoding_attempt}: {str(e)}")
                continue
        
        try:
            if isinstance(filename, bytes):
                temp = filename.decode('latin1', 'replace')
            else:
                temp = filename
                
            normalized = unicodedata.normalize('NFC', temp)
            fixed = ftfy.fix_text(normalized)
            app_logger.debug(f"Normalizado e corrigido: {repr(fixed)}")
            return fixed
        except Exception as e:
            app_logger.error(f"Erro na normalização: {str(e)}")
        
        return remove_surrogates(filename)
    except Exception as e:
        app_logger.error(f"Erro ao corrigir nome de arquivo: {str(e)}")
        return filename 